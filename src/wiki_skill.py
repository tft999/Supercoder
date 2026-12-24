"""Project-local WikiSkill trials. Suggestions are inert text, never executable uploads."""
import json
from contextlib import closing
import wiki_transaction as wt
import project_knowledge as pk
import task_trace
import skill_review

IMPACT_TITLE = "# Skill Impact\n\n> 验证门禁自动追加：技能候选的接受、拒绝、逐用例结果与来源版本。\n"


def freeze(pid, pages, title, body, cases):
    if not body.strip() or not title.strip() or not cases or len(set(cases)) != len(cases):
        raise pk.KnowledgeError("请填写技能正文、标题和不重复的验证用例")
    if any(not c.strip() or len(c)>120 or len(c.splitlines())!=1 for c in cases) or len(cases)>100:
        raise pk.KnowledgeError("需要 1 到 100 条有效的验证用例")
    with closing(pk._connect()) as con:
        old = current(con, pid, title)
        if old and cases[:len(old["cases"])] != old["cases"]:
            raise pk.Conflict("同一技能必须保留旧用例和顺序，只能在末尾追加")
        sources = source_versions(con, pid, pages)
        if old and old["digest"] == pk._digest(body):
            if sources == old["sources"] or sources.keys() != old["sources"].keys():
                raise pk.Conflict("只有原来源页修订后才可原样复验")

    return dict(body=body, digest=pk._digest(body), cases=cases, sources=sources,
                baseline_id=old["id"] if old else None,
                baseline_digest=old["digest"] if old else pk._digest(""))


def source_versions(con, pid, pages):
    versions = {}
    for p in pages:
        if (p["project_id"] != pid or p["access"] != "team" or not p["source_refs"]
                or p["status"] not in ("draft","reviewed") or p["authority"]=="personal"
                or p["memory_scope"]!="long_term" or con.execute(
                    "SELECT 1 FROM reuse_events e JOIN shared_versions s ON s.asset_id=e.asset_id "
                    "AND s.version=e.version WHERE e.derived_page_id=? AND s.state='withdrawn'",
                    (p["id"],)).fetchone()):
            raise pk.Conflict("技能来源必须是有依据、未撤回的长期团队页")
        versions[p["id"]] = dict(revision=p["revision"], digest=pk._digest(p["body"]))
    return versions


def current(con, pid, title):
    row = con.execute("""SELECT c.id, v.snapshot, v.report FROM wiki_skill_trials v
        JOIN knowledge_candidates c ON c.id=v.candidate_id
        WHERE c.project_id=? AND c.title=? AND v.active=1""",(pid,title)).fetchone()
    if row:
        return dict(id=row["id"], score=json.loads(row["report"])["after"], **json.loads(row["snapshot"]))


def trial(con, cid):
    row = con.execute("SELECT * FROM wiki_skill_trials WHERE candidate_id=?", (cid,)).fetchone()
    if row:
        return dict(**json.loads(row["snapshot"]), active=bool(row["active"]),
                    report=json.loads(row["report"]) if row["report"] else None)


def check_sources(con, candidate, snapshot):
    pages = [pk.get_wiki_page(key) for key in candidate["page_ids"]]
    if source_versions(con, candidate["project_id"], pages) != snapshot["sources"]:
        raise pk.Conflict("来源页已变化，请根据最新证据重新提案")


def compare(con, candidate, snapshot, tid):
    """Require one real recorded test exit per arm and case, bound to frozen content."""
    pid = candidate["project_id"]
    old = current(con,pid,candidate["title"])
    if (old["id"] if old else None) != snapshot["baseline_id"]:
        raise pk.Conflict("基线已更新，不能用旧对照覆盖新版")
    check_sources(con, candidate, snapshot)
    if pk.get_task(tid).get("task_kind")=="holdout":
        raise pk.Conflict("留出测试不能参与候选验证")
    packet = task_trace.get(pid,tid)
    if packet["status"] in ("legacy","collecting"):
        raise pk.Conflict("请先完成并冻结验证任务")
    if set(candidate.get("evidence_refs",[])) & {x["id"] for x in packet["raw"]}:
        raise pk.Conflict("验证任务不能作为提案证据")
    if any(set(p["source_refs"]) & {x["id"] for x in packet["raw"]}
           for p in (pk.get_wiki_page(key) for key in candidate["page_ids"])):
        raise pk.Conflict("验证任务不能同时作为技能来源")
    row = con.execute("SELECT plan FROM skill_validation_runs WHERE candidate_id=? AND task_id=?",
                      (candidate["id"], tid)).fetchone()
    if not row:
        raise pk.Conflict("验证任务与此提案不匹配")
    plan = json.loads(row[0]) if row[0] else skill_review.plan(skill_review.DEFAULT, "")
    suites = dict(skill_review.suites(plan, snapshot["cases"]))
    expected = {(skill_review.run_id(suite,arm),i): (digest,case) for arm,digest in (
        ("baseline",snapshot["baseline_digest"]),("candidate",snapshot["digest"]))
        for suite, names in suites.items() for i,case in enumerate(names)}
    results = {}
    for event in packet["events"]:
        if event["kind"]!="test":
            continue
        key = event["run_id"],event["seq"]
        if key not in expected or key in results:
            raise pk.Conflict("验证任务必须只包含成对的 baseline 和 candidate 测试")
        raw = con.execute("SELECT content_path FROM raw_sources WHERE id=? AND task_id=? AND project_id=?",
                          (event["raw_id"],tid,pid)).fetchone()
        if not raw:
            raise pk.Conflict("缺少测试证据")
        path = (pk._content_root()/raw[0]).resolve()
        if path.parent != (pk._space_root(pid)/"raw"/event["raw_id"]).resolve() or not path.is_file():
            raise pk.Conflict("测试证据路径无效")
        data = path.read_bytes()
        if not any(x["id"]==event["raw_id"] and x["content_digest"]==pk._digest(data) for x in packet["raw"]):
            raise pk.Conflict("验证记录已变化")
        record = json.loads(data)
        if (record["tool"] != expected[key][0] or record["truncated"] or
                record["content"].split("\n",1)[0] != expected[key][1] or
                record["exit_code"] != event["exit_code"] or record["exit_code"] not in (0,1)):
            raise pk.Conflict("测试记录的技能摘要、用例、完整性或退出码不符")
        results[key] = (record["exit_code"]==0, event["raw_id"], record["content"].partition("\n")[2][:500])
    if results.keys()!=expected.keys():
        raise pk.Conflict("缺少配对测试，保持原版本")
    pairs = {}
    for suite,names in suites.items():
        pairs[suite] = []
        for i,name in enumerate(names):
            pair = dict(case=name)
            for arm in ("baseline","candidate"):
                passed, raw_id, detail = results[skill_review.run_id(suite,arm),i]
                pair.update({arm:passed, arm+"_evidence":raw_id, arm+"_detail":detail})
            pairs[suite].append(pair)
    cases = [{k:row[k] for k in ("case","baseline","candidate")} for row in pairs["fixed"]]
    before = sum(x["baseline"] for x in cases)
    after = sum(x["candidate"] for x in cases)
    best = max(before, old["score"] if old else 0)
    # An expanded suite must not hide regressions on previously verified cases.
    required = {x["case"] for x in cases if x["baseline"]}
    if old:
        prior = trial(con, old["id"])["report"]
        required.update(x["case"] for x in prior["cases"] if x["candidate"])
    regressions = [x["case"] for x in cases if x["case"] in required and not x["candidate"]]
    # Rebind an unchanged policy to a new revision without claiming an accuracy gain.
    revalidated = bool(old and old["digest"]==snapshot["digest"] and
                       old["sources"].keys()==snapshot["sources"].keys() and
                       old["sources"]!=snapshot["sources"] and snapshot["cases"]==old["cases"]
                       and before==after==old["score"] and not regressions and
                       all(c["baseline"]==c["candidate"] for c in cases))
    neutral = (not revalidated and not regressions and before==after==best and
               snapshot["baseline_digest"]!=snapshot["digest"] and
               all(c["baseline"]==c["candidate"] for c in cases))
    gained = [x["case"] for x in cases if x["candidate"] and not x["baseline"]]
    report = dict(task_id=tid, cases=cases, before=before, after=after, best=best, neutral=neutral,
                gained=gained, behavior_improved=bool(old and gained and after>best and not regressions),
                regressions=regressions, revalidated=revalidated, improved=after>best and not regressions)
    skill_review.summarize(report, plan, pairs)
    return report


def base_snapshot(con, snapshot):
    """Return the frozen baseline skill body for a candidate trial."""
    if not snapshot["baseline_id"]:
        if snapshot["baseline_digest"] != pk._digest(""):
            raise pk.Conflict("基线技能摘要与空正文不符")
        return "", snapshot["baseline_digest"]
    row = con.execute("SELECT snapshot FROM wiki_skill_trials WHERE candidate_id=?",
                      (snapshot["baseline_id"],)).fetchone()
    if not row:
        raise pk.Conflict("缺少基线技能版本")
    base = json.loads(row["snapshot"])
    if base["digest"] != snapshot["baseline_digest"] or pk._digest(base["body"]) != base["digest"]:
        raise pk.Conflict("基线技能正文与摘要不符")
    return base["body"], base["digest"]


def _active_rows(con, project_id):
    return con.execute("""
        SELECT c.*, v.snapshot, v.report FROM wiki_skill_trials v
        JOIN knowledge_candidates c ON c.id=v.candidate_id
        WHERE c.project_id=? AND v.active=1 ORDER BY c.title""", (project_id,)).fetchall()


def active_skills(project_id, task_id=None):
    """Return the frozen active skill set. Only these are provisioned to executors."""
    with closing(pk._connect()) as con:
        return available(con, project_id, task_id)


def available(con, project_id, task_id=None, *, history=False):
    if task_id:
        if not con.execute("SELECT 1 FROM project_tasks WHERE id=? AND project_id=?",
                           (task_id, project_id)).fetchone():
            raise pk.NotFound("任务不属于当前项目")
        rows = con.execute("""SELECT c.*,v.snapshot,v.report FROM task_skill_pins p
            JOIN wiki_skill_trials v ON v.candidate_id=p.candidate_id
            JOIN knowledge_candidates c ON c.id=p.candidate_id
            WHERE p.task_id=? AND c.project_id=? ORDER BY c.title""", (task_id, project_id))
    else:
        rows = _active_rows(con, project_id)
    latest = None
    if task_id and not history:
        record = con.execute("SELECT decision FROM skill_boundaries WHERE task_id=? ORDER BY epoch DESC LIMIT 1",(task_id,)).fetchone()
        if record:
            latest = {s["id"] for s in json.loads(record[0])["selected"]}
    out = []
    for row in rows:
        if latest is not None and row["id"] not in latest:
            continue
        snapshot = json.loads(row["snapshot"])
        if pk._digest(snapshot["body"]) != snapshot["digest"]:
            raise pk.Conflict("技能正文与冻结摘要不一致")
        stale = False
        for key, meta in snapshot["sources"].items():
            page = con.execute("""SELECT revision FROM wiki_pages WHERE id=? AND project_id=?
                AND access='team' AND status IN ('draft','reviewed') AND authority!='personal'
                AND memory_scope='long_term' AND NOT EXISTS (
                  SELECT 1 FROM reuse_events e JOIN shared_versions s
                  ON e.asset_id=s.asset_id AND e.version=s.version
                  WHERE e.derived_page_id=? AND s.state='withdrawn')""",(key, project_id,key)).fetchone()
            if not page:
                break
            stale |= page[0] != meta["revision"]
        else:
            out.append(dict(
            stale=stale, candidate_id=row["id"], title=row["title"], status=row["status"],
            scope=row["scope"], abstract=row["abstract"],
            body=snapshot["body"], digest=snapshot["digest"], cases=snapshot["cases"],
            sources=snapshot["sources"], baseline_id=snapshot["baseline_id"],
            report=json.loads(row["report"]) if row["report"] else None,
            page_ids=json.loads(row["page_ids_json"] or "[]"),
            reviewed_by=row["reviewed_by"], reviewed_at=row["reviewed_at"],
        ))
    return out


def impact_text(project_id):
    """Read the program-maintained skill impact tracker."""
    pk.get_project(project_id)
    path = pk._space_root(project_id) / "wiki" / "skill-impact.md"
    return wt.read_text(path) or IMPACT_TITLE


def record_impact(con, candidate, trial, report, reviewer, status, comment=""):
    """Append one gate outcome to wiki/skill-impact.md inside the caller's transaction."""
    pid = candidate["project_id"]
    path = pk._space_root(pid) / "wiki" / "skill-impact.md"
    old = wt.read_text(path) or IMPACT_TITLE
    snapshot = trial if "digest" in trial else json.loads(trial["snapshot"])
    lines = [
        f"## [{pk._now()}] {candidate['title']} · "
        + ("accepted" if status == "accepted" else "rejected"),
        f"- candidate: {candidate['id']}",
        f"- baseline: {snapshot.get('baseline_id') or 'empty'}",
        "- rationale: " + task_trace.redact(candidate.get("abstract") or "").replace("\n"," ")[:400],
        f"- skill digest: {snapshot['digest']}",
        "- source pages: " + ", ".join(
            f"{page_id}@r{meta['revision']} {meta['digest']}" for page_id, meta in snapshot["sources"].items()),
    ]
    if report:
        if report.get("neutral"):
            lines.append("- reserve: neutral (not activated)")
        lineage=con.execute("SELECT kind,parent,details FROM skill_origins WHERE candidate_id=?",
                            (candidate["id"],)).fetchone()
        if lineage:
            lines.append(f"- origin: {lineage[0]} {lineage[1]}")
        cases = report.get("cases") or []
        lines.append(f"- validation task: {report.get('task_id', '')}")
        lines.append(f"- score: baseline {report['before']}/{len(cases)} -> candidate "
                     f"{report['after']}/{len(cases)} (best {report['best']})")
        lines.append("- cases: " + "; ".join(
            f"{c['case']} {'pass' if c['baseline'] else 'fail'} -> "
            f"{'pass' if c['candidate'] else 'fail'}" for c in cases))
    else:
        lines.append("- validation: not run (manual rejection)")
    lines.append(f"- reviewer: {reviewer or 'unknown'}")
    if comment:
        lines.append("- note: " + comment[:500].replace("\n", " "))
    pk._write(path, old.rstrip() + "\n\n" + "\n".join(lines) + "\n")
    pk._git_commit([path], f"knowledge({pid}): skill impact {candidate['title']}")
