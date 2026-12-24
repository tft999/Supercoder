"""Project review queue derived from durable artifacts, never from session state.

For the first slice each frozen work packet is one improvement item. The existing
review, draft and validate endpoints are its commands. No worker or model runs
when reading the queue.
"""
from collections import defaultdict
from contextlib import closing
import json
from threading import Lock

import project_knowledge as pk


def _next(item):
    latest = item["candidates"][-1] if item["candidates"] else None
    if latest:
        if latest["status"] == "accepted":
            return ("published" if latest["active"] else "inactive", None)
        if latest["status"] == "rejected":
            return "rejected", "revise_or_stop"
        if latest["status"] == "reviewing" and latest["after"] is not None:
            return "awaiting_review", "review_skill"
        if latest["run_status"] == "open":
            return "validating", "inspect_run"
        if latest["run_status"] == "done":
            if latest["run_outcome"] == "failure":
                return "validation_failed", "retry_validation"
            return "awaiting_gate", "resume_gate"
        return "awaiting_validation", "validate"
    state = item["wiki_status"]
    if state == "applied":
        if item.get("deferred"):
            return "wiki_only", "refresh" if item["proposals"][-1].get("refresh_skills") else None
        return "wiki_applied", "draft_if_needed"
    if state == "skipped":
        return "skipped", None
    if state == "preview":
        return "wiki_review", "decide_digest"
    if state == "rejected":
        return "wiki_rejected", "revise_or_stop"
    if not item["evidence_count"]:
        return "insufficient_evidence", None
    if item["acceptance"].get("missing"):
        return "incomplete_checks", "review_missing_checks"
    if item["observations"]:
        if any(o["failed_checks"] for o in item["observations"]):
            return "counterexample_review", "check_scope_and_environment"
        if item["acceptance"]["status"] == "passed":
            return "reuse_observed", "preview_digest"
    return "pending", "preview_digest"


def _observations(packet):
    for feedback in packet.get("skill_feedback", []):
        tests = feedback["tests"]
        yield dict(candidate_id=feedback["candidate_id"], digest=feedback["digest"],
                   checks=[t["raw_id"] for t in tests],
                   failed_checks=[t["raw_id"] for t in tests if t["exit_code"] != 0])


def queue(pid):
    with closing(pk._connect()) as con:
        con.execute("BEGIN")
        return _read(con, pid)


def _read(con, pid):
    items = {}
    uses = defaultdict(list)
    for row in con.execute("""SELECT c.task_id,c.status,c.packet,t.owner FROM task_consolidations c
        JOIN project_tasks t ON t.id=c.task_id
        WHERE t.project_id=? AND t.task_kind='work' AND c.status!='excluded'
        ORDER BY c.rowid DESC""", (pid,)):
        tid = row["task_id"]
        packet = json.loads(row["packet"])
        observations = list(_observations(packet))
        for obs in observations:
            uses[obs["candidate_id"]].append(tid)
        items[tid] = dict(task_id=tid, owner=row["owner"], wiki_status=row["status"],
                          evidence_count=len(packet.get("raw", [])),
                          acceptance=packet.get("acceptance", {"status":"unverified"}),
                          observations=observations, proposals=[], candidates=[])
    for r in con.execute("""SELECT p.task_id,p.id,p.status,p.result FROM task_proposals p
        JOIN project_tasks t ON p.task_id=t.id WHERE t.project_id=? ORDER BY p.rowid""", (pid,)):
        if r["task_id"] in items:
            result = json.loads(r["result"] or "{}")
            items[r["task_id"]]["proposals"].append(dict(
                id=r["id"], status=r["status"], page_id=result.get("page_id"),
                revision=result.get("revision"),pages=result.get("pages",[]),observation=result.get("observation"),
                refresh_skills=result.get("refresh_skills",[])))
    for r in con.execute("""SELECT d.* FROM skill_deferrals d JOIN project_tasks t ON t.id=d.task_id
        WHERE t.project_id=?""",(pid,)):
        if r["task_id"] in items:
            items[r["task_id"]]["deferred"] = dict(r)
    origins = {}
    submitted = {row[0] for row in con.execute("SELECT candidate_id FROM market_submissions WHERE project_id=? AND state='pending'",(pid,))}
    for r in con.execute("""SELECT o.parent,c.id,c.status,v.active,v.report,v.snapshot,
            t.id AS validation_id,t.status AS run_status,t.outcome AS run_outcome
        FROM skill_origins o JOIN knowledge_candidates c ON c.id=o.candidate_id
        JOIN wiki_skill_trials v ON v.candidate_id=c.id
        LEFT JOIN skill_validation_runs a ON a.candidate_id=c.id
        LEFT JOIN project_tasks t ON t.id=a.task_id AND t.project_id=c.project_id
        WHERE c.project_id=? AND o.kind='work' ORDER BY o.rowid""", (pid,)):
        if r["parent"] not in items:
            continue
        report = json.loads(r["report"] or "{}")
        snap = json.loads(r["snapshot"])
        origins[r["id"]] = r["parent"]
        items[r["parent"]]["candidates"].append(dict(
            id=r["id"], status=r["status"], active=bool(r["active"]),
            digest=snap["digest"], baseline_id=snap["baseline_id"],
            pages={k:v["revision"] for k,v in snap["sources"].items()},
            validation_id=report.get("task_id", r["validation_id"]),
            run_status=r["run_status"], run_outcome=r["run_outcome"],
            before=report.get("before"), after=report.get("after"),
            revalidated=bool(report.get("revalidated")),
            gained=report.get("gained", []), regressions=report.get("regressions", []),
            behavior_improved=bool(report.get("behavior_improved")),
            observed_in=uses[r["id"]]))
    for item in items.values():
        for obs in item["observations"]:
            obs["origin_task"] = origins.get(obs["candidate_id"])
        for candidate in item["candidates"]:
            candidate["state"],candidate["next_action"]=(
                ("market_pending",None) if candidate["id"] in submitted else _next({"candidates":[candidate]})
            )
        pending=[c for c in item["candidates"] if c["status"] in ("reviewing","proposed")]
        current=next((c for c in reversed(pending) if c["id"] not in submitted),pending[-1] if pending else None)
        item["state"],item["next_action"]=(current["state"],current["next_action"]) if current else _next(item)
    return list(items.values())


def item(pid, tid):
    return next((row for row in queue(pid) if row["task_id"] == tid), None)


# Prevent concurrent double-clicks within the local FastAPI worker. After a
# restart the persisted preview/candidate is authoritative.
_advancing = Lock()


def advance(pid, tid, actor, step, consent, cases):
    """Propose one change only. Approval, validation and activation stay separate."""
    import task_digest
    import wiki_skill_loop
    if not consent:
        raise pk.Forbidden("需要先确认本次模型调用与团队材料范围")
    if not _advancing.acquire(blocking=False):
        raise pk.Conflict("正在生成提案，请稍后核对待办")
    try:
        current = item(pid, tid)
        if not current:
            raise pk.NotFound("找不到已冻结的工作任务")
        if step == "wiki":
            if current["state"] not in ("pending","reuse_observed","counterexample_review"):
                raise pk.Conflict("当前状态不允许自动整理，请核对证据、反例或已有预览")
            client = _client()
            preview = task_digest.preview(pid, tid, actor, client=client, include_team_wiki=True)
            return dict(step=step, preview=preview, next_action="decide_digest",
                        calls=getattr(client,"receipts",[]))
        if step=="refresh":
            return _refresh(pid,tid,actor)
        if step != "skill" or current["state"] != "wiki_applied":
            raise pk.Conflict("请先审核 Wiki 变更或检查已有候选")
        if not cases or not all(case.strip() for case in cases):
            raise pk.KnowledgeError("请提供独立验证用例")
        from task_trace import get
        work_checks = {event.get("check") for event in get(pid,tid)["events"]}
        if any(case.strip() in work_checks for case in cases):
            raise pk.KnowledgeError("不能用工作任务原检查充当独立验证用例")
        page = current["proposals"][-1]
        if pk.get_wiki_page(page["page_id"])["revision"] != page["revision"]:
            raise pk.Conflict("来源页已修订，请重新核对")
        client = _client()
        candidate = wiki_skill_loop.propose(pid, tid, actor, client=client, consent=True, validation_cases=cases,
                                             required_source=(page["page_id"],page["revision"]))
        calls = getattr(client,"receipts",[])
        if candidate.get("decision")=="defer":
            _defer(pid,tid,page,actor,candidate["reason"])
            return dict(step=step,decision="defer",reason=candidate["reason"],calls=calls,
                        next_action="refresh" if page.get("refresh_skills") else None)
        return dict(step=step, candidate_id=candidate["id"], title=candidate["title"],
                    body=candidate["trial"]["body"], cases=candidate["trial"]["cases"],
                    decision="propose", operation="revise" if candidate["trial"]["baseline_id"] else "create",
                    baseline_id=candidate["trial"]["baseline_id"], rationale=candidate["abstract"],calls=calls,
                    next_action="preview_validation")
    finally:
        _advancing.release()


@pk.atomic_write
def _refresh(pid,tid,actor):
    import skill_cycle, wiki_skill, task_trace
    current=next(row for row in _read(pk._connect(),pid) if row["task_id"]==tid)
    if current["state"]!="wiki_only" or current["next_action"]!="refresh":
        raise pk.Conflict("仅已审核且暂缓修改技能的任务可以原样复验")
    proposal=current["proposals"][-1]
    key=proposal["page_id"]
    if pk.get_wiki_page(key)["revision"]!=proposal["revision"]:
        raise pk.Conflict("来源已变化，请复核最新任务")
    matches=[s for s in wiki_skill.available(pk._connect(),pid)
             if s["candidate_id"] in proposal["refresh_skills"] and s["stale"] and key in s["sources"]]
    if len(matches)!=1:
        raise pk.Conflict("无法唯一确定待复验的版本，请手动检查来源")
    old=matches[0]
    if any(pk.get_wiki_page(k)["revision"]!=v["revision"] for k,v in old["sources"].items() if k!=key):
        raise pk.Conflict("其他来源也已变更，请手动复核")
    if set(old["cases"]) & {e.get("check") for e in task_trace.get(pid,tid)["events"]}:
        raise pk.Conflict("工作检查不能兼作独立验证")
    candidate=pk.create_candidate(pid,title=old["title"],scope=old["scope"],abstract=old["abstract"],
        page_ids=old["page_ids"],target_resource_type="skill",skill_body=old["body"],
        validation_cases=old["cases"],proposed_by=actor)
    skill_cycle.origin(candidate["id"],"work",tid,dict(actor=actor,via="refresh"))
    return dict(step="refresh",candidate_id=candidate["id"],baseline_id=old["candidate_id"],
                cases=old["cases"],digest=old["digest"],next_action="preview_validation")


def _client():
    import llm
    client = llm.get_llm()
    if client is None:
        raise pk.KnowledgeError("未配置平台模型，保留待办和手工提案入口")
    return client


@pk.atomic_write
def _defer(pid, tid, page, actor, reason):
    source = pk.get_wiki_page(page["page_id"])
    if source["project_id"] != pid or source["revision"] != page["revision"]:
        raise pk.Conflict("来源页已变化，请重新核对")
    pk._connect().execute("INSERT INTO skill_deferrals VALUES(?,?,?,?,?,?)",
                          (tid,page["page_id"],page["revision"],reason,actor,pk._now()))
