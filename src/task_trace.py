"""Task-scoped, append-only execution evidence and frozen consolidation inputs."""
import json
import re
from contextlib import closing

import project_knowledge as pk

KINDS = {"input", "tool_call", "tool_result", "patch", "test", "feedback", "error"}
LIMIT = 32768


def redact(text):
    text = re.sub(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)",
                  "[REDACTED]", text)
    text = re.sub(r"(?i)\b(?:Bearer\s+\S+|sk-[\w-]{12,}|gh[pousr]_\w+)", "[REDACTED]", text)
    return re.sub(r"""(?im)((?<![\w-])[\w-]*(?:password|passwd|secret|token|api[_-]?key|authorization|cookie)["']?\s*[:=]\s*).*""",
                  r"\1[REDACTED]", text)


@pk.atomic_write
def append(project_id, task_id, actor, run_id, seq, kind, content, exit_code=None,
           tool="", truncated=False, *, phase="", patch_digest="", required_checks=None,
           skill_id="", skill_digest=""):
    task = pk.get_task(task_id)
    if task["project_id"] != project_id:
        raise pk.NotFound("任务不属于当前项目")
    if not actor:
        raise pk.Forbidden("请先登录")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", run_id) or seq < 0 or kind not in KINDS:
        raise pk.KnowledgeError("无效的运行、序号或事件类型")
    if (kind == "test") != (exit_code is not None):
        raise pk.KnowledgeError("仅测试事件需要退出码")
    key = (task_id, run_id, seq)
    metadata = {}
    if phase or patch_digest or required_checks:
        if task["task_kind"] != "work":
            raise pk.KnowledgeError("工作验收字段不能用于验证或留出任务")
        if not re.fullmatch("[0-9a-f]{64}", patch_digest):
            raise pk.KnowledgeError("需提供 SHA-256 补丁摘要")
        metadata["patch_digest"] = patch_digest
        if kind == "patch" and required_checks and not phase:
            if any(not name.strip() or name != name.strip() or len(name)>180 or redact(name)!=name or "\n" in name
                   for name in required_checks):
                raise pk.KnowledgeError("必测项名称无效")
            metadata["required_checks"] = sorted(set(required_checks))
        elif kind == "test" and phase in ("baseline","attempt","final","regression") and not required_checks:
            name = redact(content.partition("\n")[0]).strip()
            if not name or len(name)>180:
                raise pk.KnowledgeError("测试事件第一行需要用例名")
            metadata.update(phase=phase, check=name)
        else:
            raise pk.KnowledgeError("补丁需声明必测项，测试需声明阶段")
    if skill_id or skill_digest:
        if not skill_id or not skill_digest or kind!="test" or run_id.startswith("cand_") or task["task_kind"]!="work":
            raise pk.KnowledgeError("使用独立运行 ID、技能版本及摘要关联工作测试")
        metadata.update(skill_id=skill_id, skill_digest=skill_digest)
    fields = [kind, content, exit_code, tool, truncated, actor]
    digest = pk._digest(json.dumps(fields + ([metadata] if metadata else [])))
    conn = pk._connect()
    old = conn.execute("SELECT * FROM task_events WHERE task_id=? AND run_id=? AND seq=?", key).fetchone()
    if old:
        if old["digest"] != digest:
            raise pk.Conflict("同一事件已保存不同内容")
        return dict(raw_id=old["raw_id"], duplicate=True)
    if task["status"] == "done":
        raise pk.Conflict("任务已结束，证据清单已冻结")
    if skill_id or (kind == "test" and run_id.startswith("cand_") and task["knowledge_mode"] in ("skills","auto")):
        import wiki_skill
        # A final regression can exercise a method applied earlier in this task.
        # Search hits and fetched but unapplied skills do not qualify.
        historical = False
        if skill_id and phase == "regression" and task["knowledge_mode"] == "auto":
            historical = any(
                decision.get("action") == "apply"
                and any(item["id"] == skill_id for item in decision["selected"])
                for (raw,) in conn.execute(
                    "SELECT decision FROM skill_boundaries WHERE task_id=?", (task_id,)
                )
                for decision in [json.loads(raw)]
            )
        pin = next((s for s in wiki_skill.available(conn, project_id, task_id, history=historical)
                    if s["candidate_id"] == (skill_id or run_id)), None)
        if not pin or (skill_digest or tool) != pin["digest"] or not content.strip():
            raise pk.Conflict("测试事件与任务固定的技能版本或摘要不一致")
    clean = redact(content)
    payload = dict(run_id=run_id, seq=seq, kind=kind, tool=redact(tool)[:120],
                   content=clean[:LIMIT], truncated=truncated or len(clean) > LIMIT,
                   exit_code=exit_code)
    if metadata:
        payload.update(metadata)
    source = {"test": "test_report", "input": "human_document",
              "feedback": "task_feedback"}.get(kind, "agent_trace")
    raw = pk.add_raw_source(project_id, source, json.dumps(payload, ensure_ascii=False),
                            filename="event.json", task_id=task_id, via_agent="dsh",
                            actor=actor, source_version=f"{run_id}:{seq}", summary=kind)
    conn.execute("INSERT INTO task_events(task_id,run_id,seq,digest,kind,exit_code,raw_id) "
                 "VALUES(?,?,?,?,?,?,?)", (*key, digest, kind, exit_code, raw["id"]))
    if metadata:
        conn.execute("INSERT INTO task_event_context VALUES(?,?)", (raw["id"], json.dumps(metadata)))
    return dict(raw_id=raw["id"], duplicate=False)


def final_checks(events):
    """Only checks following the last declared patch can attest to that patch."""
    patch = None
    checks = {}
    baseline = {}
    for e in events:
        if e.get("phase") == "baseline":
            baseline.setdefault(e["check"], e["exit_code"])
        if e["kind"] == "patch":
            patch = e
            checks.clear()
        elif (patch and e.get("phase") in ("final","regression")
              and patch.get("patch_digest") and patch["patch_digest"] == e.get("patch_digest")):
            checks[e["check"]] = (e, baseline.get(e["check"]))
    return patch, checks


def acceptance(events):
    patch, checks = final_checks(events)
    results = {name: e["exit_code"] for name, (e, _) in checks.items()}
    required = (patch or {}).get("required_checks", [])
    missing = sorted(set(required) - results.keys())
    status = ("unverified" if not required or missing else
              "failed" if any(results.values()) else "passed")
    return dict(status=status, patch_digest=(patch or {}).get("patch_digest"),
                missing=missing, results=results)


def snapshot(conn, task):
    tid = task["id"]
    pid = task["project_id"]
    raw = [dict(row) for row in conn.execute(
        "SELECT id,source_type,content_digest FROM raw_sources WHERE project_id=? AND task_id=? ORDER BY rowid",
        (pid, tid))]
    events = [dict(row) for row in conn.execute(
        "SELECT run_id,seq,kind,raw_id,exit_code FROM task_events WHERE task_id=? ORDER BY rowid", (tid,))]
    contexts = dict(conn.execute("""SELECT m.raw_id,m.context FROM task_event_context m
        JOIN task_events e ON e.raw_id=m.raw_id WHERE e.task_id=?""",(tid,)))
    for event in events:
        if event["raw_id"] in contexts:
            event.update(json.loads(contexts[event["raw_id"]]))
    receipts = []
    for row in conn.execute("SELECT * FROM retrieval_receipts WHERE project_id=? AND task_id=? ORDER BY rowid",
                            (pid, tid)):
        hits = [{k: hit.get(k) for k in ("page_id", "revision", "git_commit")}
                for hit in json.loads(row["results_json"])]
        receipts.append(dict(id=row["id"], hits=hits, used_pages=json.loads(row["used_pages_json"])))
    shared = [dict(r) for r in conn.execute(
        "SELECT e.id,e.receipt_id,e.asset_id,e.version,e.action FROM reuse_events e "
        "JOIN retrieval_receipts r ON r.id=e.receipt_id WHERE e.project_id=? AND r.project_id=? AND r.task_id=?",
        (pid, pid, tid))]
    feedback = []
    if task["knowledge_mode"] in ("skills","auto") and task["task_kind"] == "work":
        import wiki_skill
        for pin in wiki_skill.available(conn, pid, tid, history=True):
            tests = [e for e in events if e["kind"] == "test" and e.get("skill_id",e["run_id"]) == pin["candidate_id"]]
            if tests:
                feedback.append(dict(candidate_id=pin["candidate_id"], title=pin["title"],
                                     digest=pin["digest"], sources=pin["sources"], tests=tests))
    boundaries = [dict(epoch=r[0],event_count=r[1],decision=json.loads(r[2])) for r in conn.execute(
        "SELECT epoch,event_count,decision FROM skill_boundaries WHERE task_id=? ORDER BY epoch",(tid,))]
    searches = [dict(id=r[0],epoch=r[1],decision=json.loads(r[2]),fetched=json.loads(r[3]),outcome=r[4])
                for r in conn.execute("SELECT id,epoch,decision,fetched,outcome FROM skill_searches WHERE task_id=? ORDER BY rowid",(tid,))]
    codes = [e["exit_code"] for e in events if e["kind"] == "test"]
    final = acceptance(events)
    historical = "unverified" if not codes else "failed" if any(codes) else "passed"
    return dict(task_id=tid, project_id=pid, title=redact(task["title"]), description=redact(task["description"] or ""),
                outcome=task["outcome"], summary=redact(task["completion_summary"] or ""),
                raw=raw, events=events, skill_feedback=feedback, boundaries=boundaries, searches=searches, receipts=receipts, shared=shared,
                acceptance=final, historical_verification=historical,
                verification=final["status"] if any("patch_digest" in e for e in events) else historical)


def read_task(conn, project_id, task_id):
    task = conn.execute("SELECT * FROM project_tasks WHERE id=? AND project_id=?",
                        (task_id, project_id)).fetchone()
    if not task:
        raise pk.NotFound("任务不属于当前项目")
    return task


def read_trace(conn, task):
    row = conn.execute("SELECT status,packet FROM task_consolidations WHERE task_id=?",
                       (task["id"],)).fetchone()
    if row:
        return dict(status=row["status"], **json.loads(row["packet"]))
    return dict(status="legacy" if task["status"] == "done" else "collecting",
                **snapshot(conn, task))


def get(project_id, task_id):
    with closing(pk._connect()) as conn:
        return read_trace(conn, read_task(conn, project_id, task_id))
