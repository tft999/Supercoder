"""Project-scoped, opt-in maintenance for the single-process team server."""

import json
import logging
import project_policy
import threading
import uuid
from contextlib import closing
from types import SimpleNamespace

import project_knowledge as pk
import task_trace
import task_digest
import skill_batches
import skill_maintainer
import wiki_skill_loop

log = logging.getLogger(__name__)
lock = threading.Lock()


def evaluator(pid):
    return project_policy.evaluator(pid)


def status(pid):
    with closing(pk._connect()) as con:
        maintenance = skill_maintainer.status(con,pid)
        setting = con.execute(
            "SELECT * FROM learning_settings WHERE project_id=?", (pid,)
        ).fetchone()
        jobs = [
            dict(row)
            for row in con.execute(
                """
            SELECT j.task_id,t.title,j.message,j.updated_at,
            CASE WHEN t.status='open' THEN 'working' ELSE j.state END state
            FROM learning_jobs j JOIN project_tasks t ON j.task_id=t.id
            JOIN learning_settings s ON s.consent_id=j.consent_id AND s.project_id=j.project_id
            WHERE j.project_id=? ORDER BY j.updated_at DESC,j.rowid DESC LIMIT 100""",
                (pid,),
            )
        ]
    policy = project_policy.policy(pid)
    defaults = project_policy.defaults(evaluator(pid))
    return dict(
        policy=policy,
        profiles={k:project_policy.defaults(v) for k,v in project_policy.PROFILES.items()},
        check=policy.get("check"),
        skill_wiki=maintenance,
        enabled=bool(setting),
        cases=json.loads(setting["cases"]) if setting else [],
        defaults=defaults,
        available=bool(evaluator(pid)),
        jobs=jobs,
    )


def configure(pid, actor, enabled, cases, profile="default", capture_tests=False,
              auto_wiki=False,auto_submit=False,auto_upgrade=False,skill_learning=False,method_title="",suite="",check_files=None):
    check=None
    if enabled and suite:
        import re
        if (suite not in project_policy.SUITES or profile!="default" or not check_files
                or len(set(check_files))!=len(check_files)
                or any(not re.fullmatch(r"[\w./ -]{1,180}",f) or any(
                    not part or part.startswith(".") for part in f.split("/")) for f in check_files)):
            raise pk.KnowledgeError("请指定有效检查及不重复的项目相对文件路径，不含隐藏目录或上级路径")
        check=dict(command=project_policy.SUITES[suite]+"; exit $LASTEXITCODE",files=check_files,label="work-"+suite)
    if enabled and capture_tests:
        check=project_policy.CHECKS.get(profile)
    method_title=method_title.strip()
    if (auto_upgrade or auto_submit) and not method_title:
        raise pk.KnowledgeError("请指定允许自动启用与升级的技能名称")
    spec=project_policy.resolve(profile)
    defaults=project_policy.defaults(spec)
    if enabled and profile!="default" and not cases:
        cases=defaults
    if enabled and (capture_tests or auto_submit) and profile!="http":
        raise pk.KnowledgeError("自动检查与自动送审仅适用于受限 HTTP 策略")
    consent=uuid.uuid4().hex
    if enabled and cases:
        if not spec:
            raise pk.KnowledgeError("请先配置独立验证器")
        cases = wiki_skill_loop._cases(cases)
        if defaults and set(cases) - set(defaults):
            raise pk.KnowledgeError("用例与验证器不匹配")
        if spec.endswith("http_bench:evaluate") and cases != defaults:
            raise pk.KnowledgeError("请使用完整 HTTP 验证集")
    with closing(pk._connect()) as con, con:
        if enabled:
            if not con.execute(
                "INSERT OR IGNORE INTO learning_settings VALUES(?,?,?,?,?,?)",
                (
                    pid,
                    actor,
                    consent,
                    spec,
                    json.dumps(cases),
                    pk._now(),
                ),
            ).rowcount:
                raise pk.Conflict("已经启用，请刷新")
            options=dict(profile=profile,check=check,method_title=method_title,capture_tests=capture_tests,auto_wiki=auto_wiki,
                         auto_submit=auto_submit,auto_upgrade=auto_upgrade)
            con.execute("INSERT OR REPLACE INTO project_learning_policy VALUES(?,?,?)",
                        (pid,consent,json.dumps(options)))
            if skill_learning:
                con.execute("""INSERT OR IGNORE INTO skill_learning SELECT ?,?,?,coalesce(max(rowid),0)
                               FROM project_tasks""",(pid,actor,uuid.uuid4().hex))
        else:
            con.execute("DELETE FROM project_learning_policy WHERE project_id=?",(pid,))
            con.execute("DELETE FROM learning_settings WHERE project_id=?", (pid,))
    return status(pid)


def check_session(tid, session):
    with closing(pk._connect()) as con:
        if not con.execute(
            "SELECT 1 FROM workspace_activity WHERE task_id=? AND session=?",
            (tid, session),
        ).fetchone():
            raise pk.Conflict("任务已由其他会话接续，请重新核对")


def activity(pid, tid, actor, session, state):
    with closing(pk._connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        task = con.execute(
            """SELECT agent_session_id FROM project_tasks WHERE project_id=? AND id=?
            AND owner=? AND task_kind='work' AND status='open'""",
            (pid, tid, actor),
        ).fetchone()
        if not task or not task[0].startswith(session.rsplit(":", 1)[0] + ":"):
            raise pk.Conflict("任务不可用或来自其他工作区")
        if state == "paused":
            if not con.execute(
                """UPDATE workspace_activity SET state=?,updated_at=?
                WHERE task_id=? AND session=?""",
                (state, pk._now(), tid, session),
            ).rowcount:
                raise pk.Conflict("任务已由其他会话接续")
        else:
            con.execute(
                """INSERT INTO workspace_activity VALUES(?,?,?,?)
                ON CONFLICT(task_id) DO UPDATE SET session=excluded.session,state=excluded.state,
                updated_at=excluded.updated_at""",
                (tid, session, state, pk._now()),
            )
    return dict(state=state, learning=enrolled(pid, tid))


def enrolled(pid, tid):
    with closing(pk._connect()) as con:
        return bool(
            con.execute(
                """SELECT 1 FROM learning_jobs j JOIN learning_settings s
            ON s.consent_id=j.consent_id AND s.project_id=j.project_id
            WHERE j.project_id=? AND j.task_id=?""",
                (pid, tid),
            ).fetchone()
        )


def allowed_sources(pid):
    import skill_market

    market = skill_market.discover(pid, "")
    return {
        (r["version_id"], r["kind"])
        for r in market["references"]
        if not r["revoked"] and not r["updated"]
    }


@pk.atomic_write
def capture(pid, tid, actor, summary, usage="", used=()):
    """Keep the brief, delivery summary and aggregate tool counts only."""
    con = pk._connect()  # Borrowed from the enclosing atomic write.
    task = con.execute(
        """SELECT t.* FROM project_tasks t JOIN learning_jobs j ON j.task_id=t.id
        JOIN learning_settings s ON s.project_id=t.project_id AND s.consent_id=j.consent_id
        WHERE t.id=? AND t.project_id=? AND t.status='open'""",
        (tid, pid),
    ).fetchone()
    if task:
        if used:
            pairs = sorted({(s.version_id, s.kind) for s in used})
            if not set(pairs).issubset(allowed_sources(pid)):
                raise pk.Conflict("引用范围已变化，请重新核对后交付")
            receipt = task_trace.append(
                pid,
                tid,
                actor,
                "delivery_" + tid,
                3,
                "feedback",
                "本次采用的外部摘要来源（仅标注出处）" + json.dumps(pairs),
                tool="Harness · 引用",
            )
            for vid, kind in pairs:
                con.execute(
                    "INSERT OR IGNORE INTO delivery_sources VALUES(?,?,?,?)",
                    (tid, receipt["raw_id"], vid, kind),
                )
        if usage.startswith("tool-counts:"):
            try:
                counts = json.loads(usage[len("tool-counts:") :])
            except ValueError:
                counts = None
            if (
                isinstance(counts, dict)
                and counts
                and all(
                    key in {"read", "write", "shell", "other"}
                    and type(n) is int
                    and 0 <= n <= 1000000
                    for key, n in counts.items()
                )
            ):
                task_trace.append(
                    pid,
                    tid,
                    actor,
                    "delivery_" + tid,
                    2,
                    "tool_result",
                    json.dumps(counts),
                    tool="Harness · 工具次数（非验收）",
                )
        for seq, (kind, text) in enumerate(
            [
                ("input", task["title"] + "\n" + task["description"]),
                ("feedback", summary),
            ]
        ):
            if text.strip():
                task_trace.append(
                    pid,
                    tid,
                    actor,
                    "delivery_" + tid,
                    seq,
                    kind,
                    text,
                    tool="Harness · 任务摘要",
                )


def retry(pid, tid):
    with closing(pk._connect()) as con, con:
        if not con.execute(
            """UPDATE learning_jobs SET state='queued',message='',updated_at=?
                WHERE project_id=? AND task_id=? AND state='failed'
                AND consent_id IN (SELECT consent_id FROM learning_settings WHERE project_id=?)""",
            (pk._now(), pid, tid, pid),
        ).rowcount:
            raise pk.Conflict("仅可重试当前授权下的失败任务")
    return status(pid)


def authorized(job):
    with closing(pk._connect()) as con:
        return bool(
            con.execute(
                """SELECT 1 FROM learning_settings s JOIN share_members m
            ON m.project_id=s.project_id AND m.username=s.actor AND m.role='owner'
            WHERE s.project_id=? AND s.consent_id=?""",
                (job["project_id"], job["consent_id"]),
            ).fetchone()
        )


def mark(job, state, message=""):
    with closing(pk._connect()) as con, con:
        con.execute(
            "UPDATE learning_jobs SET state=?,message=?,updated_at=? WHERE task_id=? AND consent_id=?",
            (state, message, pk._now(), job["task_id"], job["consent_id"]),
        )


@pk.atomic_write
def apply_observation(job, preview):
    change=preview["change"]
    pid,tid=job["project_id"],job["task_id"]
    if not project_policy.policy(pid).get("auto_wiki") or not authorized(job):
        return False
    if (change["op"]!="create" or change.get("links")
            or change.get("evidence_kind") in ("counterexample","relation")
            or not change.get("source_refs")):
        return False
    trace=task_trace.get(pid,tid)
    acceptance = trace["acceptance"]
    if trace["outcome"]!="success" or any(acceptance["results"].values()):
        return False
    if not set(change["source_refs"]) <= {r["id"] for r in trace["raw"]}:
        return False
    if acceptance["status"] == "passed" and not preview["warnings"]:
        note = "按项目授权自动收录本次通过检查的新页面，未覆盖旧结论"
    elif (acceptance["status"] == "unverified"
          and preview["warnings"] == [task_digest.UNVERIFIED_WARNING]
          and change["body"].startswith(task_digest.UNVERIFIED_PREFIX)):
        note = "按项目授权自动收录为待验证经验，缺少完整的验收回执"
    else:
        return False
    task_digest.decide(pid,tid,preview["id"],job["actor"],True,
                       note)
    return True


@pk.atomic_write
def submit_verified(job,batch,candidate):
    import skill_market
    pid=job["project_id"]
    opts=project_policy.policy(pid)
    if not opts.get("auto_submit") or not authorized(job) or opts.get("profile")!="http":
        return False
    from dsh.workshop import http_bench
    trial=candidate["trial"]
    http_bench.policy(trial["body"])
    if not trial["report"]["eligible"] or trial["cases"]!=list(http_bench.VALIDATION):
        return False
    if not opts.get("method_title") or candidate["title"] != opts["method_title"]:
        return False
    con=pk._connect()
    base=skill_market.binding(con,trial["baseline_id"])
    if not base and con.execute("SELECT 1 FROM market_skills WHERE title=?",(candidate["title"],)).fetchone():
        return False
    if base and con.execute("SELECT 1 FROM market_submissions WHERE state='pending' AND base_version=? AND candidate_id!=?",
                            (base["id"],candidate["id"])).fetchone():
        return False
    skill_market.submit(pid,candidate["id"],job["actor"],SimpleNamespace(
        batch_id=batch["id"],project_wiki="",raw="",
        wiki="HTTP 客户端策略。仅适用于独立验证已通过的请求场景，未通过项见逐项报告。"))
    return True


def advance(job):
    pid, tid, actor = job["project_id"], job["task_id"], job["actor"]
    stage = job["stage"]
    if stage == "pending":
        if not task_trace.get(pid, tid)["raw"]:
            return mark(job, "failed", "缺少工作证据，请核对任务记录")
        mark(job, "wiki")
        preview=task_digest.preview(pid, tid, actor, include_team_wiki=True, background=True)
        if apply_observation(job,preview):
            return mark(job,"queued","已记录待验证经验" if preview["warnings"] else "已记录通过检查的新经验")
        return mark(job, "review")
    if stage == "preview":
        return mark(job, "review")
    if stage != "applied":
        return mark(job, "closed", "Wiki 已退回或跳过")
    cases = json.loads(job["cases"])
    if not cases:
        return mark(job, "closed", "已整理 Wiki，未授权独立验证")
    if evaluator(pid) != job["evaluator"]:
        raise pk.Conflict("验证器配置已改变")
    mark(job, "proposing")
    batch = skill_batches.generate(
        pid,
        actor,
        SimpleNamespace(
            task_id=tid,
            request_id="learning_" + tid,
            cases=cases,
            consent=True,
            consent_id=job["consent_id"],
        ),
    )
    if not batch["ids"]:
        return mark(job, "closed", "保留现有方法或暂缓修订")
    mark(job, "validating")
    passed = submitted = 0
    for cid in batch["ids"]:
        if not authorized(job):
            return
        candidate = pk.get_candidate(cid)
        report = candidate["trial"]["report"]
        if not report:
            wiki_skill_loop.validate(pid, cid, actor)
            report = pk.get_candidate(cid)["trial"]["report"]
        passed += int(report["eligible"])
        if report["eligible"] and project_policy.policy(pid).get("auto_submit"):
            submitted+=int(submit_verified(job,batch,pk.get_candidate(cid)))
    mark(job, "reports", f"{passed}/{len(batch['ids'])} 项达到发布条件，已送审 {submitted} 项。其余请核对公开范围")


def tick():
    if not lock.acquire(blocking=False):
        return False
    try:
        with closing(pk._connect()) as con:
            job = con.execute("""SELECT j.*,s.cases,s.actor,s.evaluator,c.status stage
                FROM learning_jobs j JOIN task_consolidations c ON c.task_id=j.task_id
                JOIN learning_settings s ON j.project_id=s.project_id AND j.consent_id=s.consent_id
                WHERE j.state IN ('queued','wiki','proposing','validating')
                   OR (j.state='review' AND c.status!='preview')
                ORDER BY j.updated_at,j.rowid LIMIT 1""").fetchone()
        if not job:
            return False
        try:
            if not authorized(job):
                raise pk.Forbidden("授权人已不再是项目负责人")
            advance(job)
        except Exception as exc:
            log.warning("Maintenance %s failed: %s", job["task_id"], type(exc).__name__)
            detail = (
                task_trace.redact(str(exc))[:180]
                if isinstance(exc, pk.KnowledgeError)
                else "请检查模型、验证器或服务配置"
            )
            mark(job, "failed", detail)
        return True
    finally:
        lock.release()


def run(stop):
    while not stop.wait(2):
        try:
            tick()
        except Exception:
            log.exception("Background maintenance unavailable")
        if not stop.is_set():
            try:
                skill_maintainer.tick()
            except Exception:
                log.exception("Skill Wiki maintenance unavailable")
