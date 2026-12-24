"""Team releases, project-local version pins and opt-in evidence excerpts."""

from contextlib import closing
import json
import re

import project_knowledge as pk
import task_trace
import wiki_skill
import skill_retrieval


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def clean(text):
    if task_trace.redact(text) != text or re.search(
        r"(?:proj|raw|task|page|kp|cand|reuse)_[0-9a-f]{8,}|[A-Za-z]:[\\/]|[\w.-]+@[\w.-]+\.",
        text,
        re.I,
    ):
        raise pk.KnowledgeError("提交内容包含内部标识、路径、邮箱或凭据，请先脱敏")
    return text.strip()


def one(con, sql, *args):
    row = con.execute(sql, args).fetchone()
    if not row:
        raise pk.NotFound("未找到对应的市场记录")
    return dict(row)


def public_report(report):
    # Keep the outcome, never expose raw logs, file locations, or private IDs.
    checks = {
        name: [{k: row[k] for k in ("case", "baseline", "candidate")} for row in cases]
        for name, cases in report["checks"].items()
    }
    data = {
        k: report[k]
        for k in (
            "before",
            "after",
            "eligible",
            "recommendation",
            "reasons",
            "gained",
            "regressions",
        )
    }
    data.update(
        checks=checks,
        options=report["plan"]["options"],
        advice=report["plan"].get("advice"),
    )
    clean(dump(data))
    return data


def binding(con, cid):
    row = con.execute(
        """SELECT v.id,v.number,v.skill_id,s.current_version,s.state
        FROM market_bindings b JOIN market_versions v ON v.id=b.version_id
        JOIN market_skills s ON s.id=v.skill_id WHERE b.candidate_id=?""",
        (cid,),
    ).fetchone()
    return dict(row) if row else None


def review_packet(con, pid, cid, wiki, excerpt, raw):
    candidate = pk.get_candidate(cid)
    if candidate["project_id"] != pid:
        raise pk.NotFound("提案不属于此项目")
    t = candidate.get("trial")
    if not t or candidate["status"] != "reviewing" or not t.get("report"):
        raise pk.Conflict("请先生成验证报告")
    if not t["sources"] or pk._digest(t["body"]) != t["digest"]:
        raise pk.Conflict("缺少来源或候选已改变")
    r = t["report"]
    if wiki_skill.compare(con, candidate, t, r["task_id"]) != r:
        raise pk.Conflict("验证报告已改变，请重新核对")
    base = binding(con, t["baseline_id"])
    if base and (base["current_version"] != base["id"] or base["state"] != "live"):
        raise pk.Conflict("市场版本已变化，请先启用当前版并重新提案")
    if not clean(wiki):
        raise pk.KnowledgeError("请填写可公开的技能说明和适用边界")
    approved = set()
    for decision in con.execute(
        """SELECT p.result FROM task_proposals p JOIN project_tasks t
            ON t.id=p.task_id WHERE t.project_id=? AND p.status='applied'""",
        (pid,),
    ):
        result = json.loads(decision[0])
        approved.update(
            (e.get("page_id"), e.get("revision")) for e in result.get("pages", [result])
        )
    for key in t["sources"]:
        if (
            pk.get_wiki_page(key)["status"] != "reviewed"
            and (key, t["sources"][key]["revision"]) not in approved
        ):
            raise pk.Conflict("请先确认来源 Wiki 的当前修订")
        if con.execute(
            "SELECT 1 FROM reuse_events WHERE derived_page_id=?", (key,)
        ).fetchone():
            raise pk.Conflict("派生材料不能再次公开，请使用本项目独立证据")
    return dict(
        title=clean(candidate["title"]),
        body=clean(t["body"]),
        digest=t["digest"],
        wiki=clean(wiki),
        project=clean(pk.get_project(pid)["project"]["name"]),
        project_wiki=clean(excerpt),
        raw=clean(raw),
        source_revisions=[v["revision"] for v in t["sources"].values()],
        baseline=base,
        report=public_report(r),
        author=candidate["proposed_by"],
    )


@pk.atomic_write
def submit(pid, cid, actor, body):
    con = pk._connect()
    old = con.execute(
        "SELECT * FROM market_submissions WHERE candidate_id=? AND project_id=?",
        (cid, pid),
    ).fetchone()
    if old:
        if old["actor"] != actor or old["batch_id"] != body.batch_id:
            raise pk.Conflict("该提案已经提交")
        return dict(id=cid, state=old["state"])
    packet = review_packet(con, pid, cid, body.wiki, body.project_wiki, body.raw)
    base = packet["baseline"]
    if base:
        previous = one(
            con,
            """SELECT m.packet FROM market_versions v JOIN market_submissions m
            ON m.candidate_id=v.candidate_id WHERE v.id=?""",
            base["id"],
        )
        packet["previous_body"] = json.loads(previous["packet"])["body"]
    text = dump(packet)
    con.execute(
        """INSERT INTO market_submissions
        (candidate_id,project_id,batch_id,actor,submitted_at,state,base_version,packet,digest)
        VALUES(?,?,?,?,?,'pending',?,?,?)""",
        (
            cid,
            pid,
            body.batch_id,
            actor,
            pk._now(),
            base["id"] if base else None,
            text,
            pk._digest(text),
        ),
    )
    return dict(id=cid, state="pending")


def queue():
    with closing(pk._connect()) as con:
        result = []
        for row in con.execute(
            "SELECT * FROM market_submissions ORDER BY state='pending' DESC,submitted_at DESC"
        ):
            packet = json.loads(row["packet"])
            if packet.get("baseline"):
                ref = packet["baseline"]
                current = one(
                    con, "SELECT * FROM market_skills WHERE id=?", ref["skill_id"]
                )
                packet["outdated"] = (
                    current["current_version"] != ref["id"]
                    or current["state"] != "live"
                )
            result.append(
                dict(
                    packet,
                    id=row["candidate_id"],
                    state=row["state"],
                    submitted_at=row["submitted_at"],
                    actor=row["actor"],
                    reviewer=row["reviewer"],
                    reason=row["reason"],
                    reviewed_digest=row["digest"],
                )
            )
        return result


def add_revision(con, sid, vid, body, actor):
    revision = con.execute(
        "SELECT coalesce(max(revision),0)+1 FROM market_wiki WHERE skill_id=?", (sid,)
    ).fetchone()[0]
    con.execute(
        "INSERT INTO market_wiki VALUES(?,?,?,?,?,?)",
        (sid, revision, vid, body, actor, pk._now()),
    )
    return revision


@pk.atomic_write
def decide(cid, actor, decision):
    con = pk._connect()
    row = one(con, "SELECT * FROM market_submissions WHERE candidate_id=?", cid)
    packet = json.loads(row["packet"])
    if actor in (row["actor"], packet["author"]):
        raise pk.Forbidden("提交人和提案人不能自审")
    if row["digest"] != decision.digest or pk._digest(row["packet"]) != row["digest"]:
        raise pk.Conflict("审批记录已更新，请刷新")
    approve = decision.approve
    reason = decision.reason.strip()
    if row["state"] != "pending":
        if (
            row["reviewer"] != actor
            or row["reason"] != reason
            or approve != (row["state"] == "published")
        ):
            raise pk.Conflict("审批记录已更新，请刷新")
        if not approve:
            return dict(state="returned")
        published = one(
            con,
            "SELECT skill_id,id version_id,number FROM market_versions WHERE candidate_id=?",
            cid,
        )
        return dict(state="published", **published)
    if not approve and not reason:
        raise pk.KnowledgeError("请填写退回原因")
    candidate = pk.get_candidate(cid)
    trial = candidate["trial"]
    if approve:
        if not con.execute(
            "SELECT 1 FROM share_members WHERE project_id=? AND username=? AND role='owner'",
            (row["project_id"], row["actor"]),
        ).fetchone():
            raise pk.Conflict("提交人已不再是项目负责人")
        check = review_packet(
            con,
            row["project_id"],
            cid,
            packet["wiki"],
            packet["project_wiki"],
            packet["raw"],
        )
        if check != {k: v for k, v in packet.items() if k != "previous_body"}:
            raise pk.Conflict("发布内容或证据已改变")
    pk.review_candidate(
        cid,
        "accept" if approve else "reject",
        actor,
        reason,
        trial["report"]["task_id"],
        market_decision=True,
    )
    state = "published" if approve else "returned"
    con.execute(
        "UPDATE market_submissions SET state=?,reason=?,reviewer=?,decided_at=? WHERE candidate_id=?",
        (state, reason, actor, pk._now(), cid),
    )
    if not approve:
        return dict(state=state)
    base = packet["baseline"]
    vid = pk._new_id("version")
    if base:
        sid = base["skill_id"]
        number = base["number"] + 1
        if (
            con.execute(
                "UPDATE market_skills SET current_version=? WHERE id=? AND current_version=? AND state='live'",
                (vid, sid, row["base_version"]),
            ).rowcount
            != 1
        ):
            raise pk.Conflict("另一个版本已经发布")
    else:
        sid = pk._new_id("skill")
        number = 1
        con.execute(
            "INSERT INTO market_skills VALUES(?,?,?,?,'live')",
            (sid, packet["title"], vid, row["project_id"]),
        )
    rev = con.execute(
        "SELECT coalesce(max(revision),0)+1 FROM market_wiki WHERE skill_id=?", (sid,)
    ).fetchone()[0]
    con.execute(
        "INSERT INTO market_versions VALUES(?,?,?,?,?,?)",
        (vid, sid, number, cid, rev, pk._now()),
    )
    add_revision(con, sid, vid, packet["wiki"], actor)
    con.execute(
        "INSERT INTO market_bindings VALUES(?,?,?,?,?)",
        (cid, row["project_id"], vid, actor, pk._now()),
    )
    return dict(state=state, skill_id=sid, version_id=vid, number=number)


def version(con, vid):
    row = one(
        con,
        """SELECT v.*,s.current_version,s.state,m.packet,m.project_id,m.digest,
              EXISTS(SELECT 1 FROM market_revocations r WHERE r.version_id=v.id) revoked
              FROM market_versions v JOIN market_skills s ON s.id=v.skill_id
              JOIN market_submissions m ON m.candidate_id=v.candidate_id WHERE v.id=?""",
        vid,
    )
    row["packet"] = json.loads(row["packet"])
    return row


@pk.atomic_write
def revise(sid, actor, body, expected):
    con = pk._connect()
    skill = one(con, "SELECT * FROM market_skills WHERE id=? AND state='live'", sid)
    if not clean(body):
        raise pk.KnowledgeError("请填写审核后的技能经验")
    rev = add_revision(con, sid, skill["current_version"], clean(body), actor)
    if rev != expected + 1:
        raise pk.Conflict("Skill Wiki 已更新，请刷新")
    return dict(revision=rev)


def recommend(con, pid, query=""):
    project = one(con, "SELECT name,description FROM projects WHERE id=?", pid)
    goal = query or project["name"] + " " + (project["description"] or "")
    rows = con.execute(
        """SELECT s.id,s.title,v.id vid,v.number,w.body,m.packet,
        EXISTS(SELECT 1 FROM market_revocations WHERE version_id=v.id) revoked
        FROM market_skills s JOIN market_versions v ON v.id=s.current_version
        JOIN market_submissions m ON v.candidate_id=m.candidate_id
        JOIN market_wiki w ON s.id=w.skill_id
        WHERE s.state='live' AND w.revision=(SELECT max(revision) FROM market_wiki WHERE skill_id=s.id)
        AND NOT EXISTS(SELECT 1 FROM market_bindings WHERE project_id=? AND version_id=v.id)""",
        (pid,),
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    skills = [
        dict(
            title=r["title"],
            candidate_id=r["id"],
            digest=r["vid"],
            scope="",
            abstract=r["body"],
        )
        for r in rows
    ]
    # Local BM25 only. Discovery must not trigger metered embedding calls.
    matches = skill_retrieval.rank(skills, goal, semantic_goal="")["selected"]
    for item in matches:
        row = by_id[item["id"]]
        packet = json.loads(row["packet"])
        item.update(
            version_id=item.pop("digest"),
            number=row["number"],
            project=packet["project"],
            available=[]
            if row["revoked"]
            else [k for k in ("project_wiki", "raw") if packet[k]],
        )
        existing = wiki_skill.current(con, pid, row["title"])
        previous = binding(con, existing["id"]) if existing else None
        if previous and previous["skill_id"] == row["id"]:
            item["replace"] = previous["id"]
            item["previous_number"] = previous["number"]
    return matches


@pk.atomic_write
def follow_method(pid):
    """Only a pre-authorized exact, unique market method. Never import private sources."""
    import project_policy
    from types import SimpleNamespace
    options=project_policy.policy(pid)
    title=options.get("method_title")
    if not title or not options.get("auto_upgrade"):
        return
    con=pk._connect()
    rows=con.execute("SELECT id,current_version FROM market_skills WHERE state='live' AND title=?",(title,)).fetchall()
    if len(rows)!=1:
        return
    sid,vid=rows[0]
    current=wiki_skill.current(con,pid,title)
    old=binding(con,current["id"]) if current else None
    if current and (not old or old["skill_id"]!=sid or old["id"]==vid):
        return
    actor=one(con,"SELECT actor FROM learning_settings WHERE project_id=?",pid)["actor"]
    bind(pid,vid,actor,SimpleNamespace(enable=True,refs=[],replace=old["id"] if old else ""))


def discover(pid, query):
    import project_policy
    options=project_policy.policy(pid)
    with closing(pk._connect()) as con:
        refs = references(con, pid)
        decision = current_rule(con, pid, refs)
        if decision:
            selected = {(s["version_id"], s["kind"]) for s in decision["sources"]}
            refs = [
                r
                for r in refs
                if decision["valid"] and (r["version_id"], r["kind"]) in selected
            ]
        return dict(
            matches=[x for x in recommend(con,pid,query)
                     if not (options.get("auto_upgrade") and x["title"]==options.get("method_title")
                     and con.execute("SELECT count(*) FROM market_skills WHERE title=? AND state='live'",(x["title"],)).fetchone()[0]==1)],
            references=refs, decision=decision, preferred=options.get("method_title","") if options.get("auto_upgrade") else ""
        )


def feedback(con, versions=None):
    """Count verified observations once per raw event, including failed tests."""
    if versions is not None and not versions:
        return {}
    scope = "" if versions is None else "WHERE version_id IN (SELECT value FROM json_each(?))"
    params = () if versions is None else (dump(list(versions)),)
    rows = con.execute(f"""
        SELECT version_id, count(DISTINCT task_id) tasks,
               sum(exit_code=0) passed, sum(exit_code!=0) failed
        FROM skill_uses {scope} GROUP BY version_id""", params)
    return {vid: dict(tasks=tasks, passed=passed, failed=failed)
            for vid, tasks, passed, failed in rows}


def activity_links(con, viewer):
    """Expose local task and Wiki navigation only within the viewer's memberships."""
    visible = {}
    for row in con.execute(
        """
        SELECT b.version_id, b.candidate_id, b.project_id, p.name, t.snapshot,
               o.parent origin, v.candidate_id=b.candidate_id AS published
        FROM market_bindings b
        JOIN projects p ON p.id=b.project_id
        JOIN share_members m ON m.project_id=b.project_id AND m.username=? AND m.role IN ('owner','reviewer')
        JOIN market_versions v ON v.id=b.version_id
        JOIN wiki_skill_trials t ON t.candidate_id=b.candidate_id
        LEFT JOIN skill_origins o ON o.candidate_id=b.candidate_id AND o.kind='work'
    """,
        (viewer,),
    ):
        pid, vid, cid = row["project_id"], row["version_id"], row["candidate_id"]
        snapshot = json.loads(row["snapshot"])
        page_ids = set(snapshot["sources"])
        task_ids = set()
        if row["origin"]:
            task_ids.add(row["origin"])
        task_ids.update(r[0] for r in con.execute(
            """SELECT DISTINCT task_id FROM skill_uses
               WHERE project_id=? AND version_id=? AND used_candidate=?""",
            (pid, vid, cid),
        ))
        tasks = []
        for tid in sorted(task_ids):
            task = con.execute(
                """SELECT t.id,t.title,count(e.raw_id) evidence FROM project_tasks t
                LEFT JOIN task_events e ON e.task_id=t.id WHERE t.id=? AND t.project_id=? GROUP BY t.id""",
                (tid, pid),
            ).fetchone()
            if task:
                tasks.append(dict(task))
        pages = []
        for page in con.execute(
            """SELECT DISTINCT p.id,p.title,p.revision,c.version_id
            FROM wiki_pages p LEFT JOIN market_citations c ON c.page_id=p.id AND c.revision=p.revision AND c.version_id=?
            WHERE p.project_id=? AND p.access='team' AND p.status!='withdrawn'""",
            (vid, pid),
        ):
            if page["id"] in page_ids or page["version_id"]:
                pages.append(
                    dict(id=page["id"], title=page["title"], revision=page["revision"])
                )
        visible.setdefault(vid, []).append(
            dict(
                project_id=pid,
                name=row["name"],
                published=bool(row["published"]),
                tasks=tasks,
                pages=pages,
            )
        )
    return visible


def catalog(viewer):
    with closing(pk._connect()) as con:
        items = []
        observations = feedback(con)
        links = activity_links(con, viewer)
        for row in con.execute(
            """SELECT s.*,i.resource_id FROM market_skills s
            JOIN resource_identities i ON i.source='legacy' AND i.source_id=s.id
            WHERE s.state='live' ORDER BY s.rowid DESC"""
        ):
            sid = row["id"]
            wiki = [
                dict(x)
                for x in con.execute(
                    """SELECT revision,body,created_at FROM market_wiki
                 WHERE skill_id=? ORDER BY revision DESC""",
                    (sid,),
                )
            ]
            versions = []
            for v in con.execute(
                "SELECT id FROM market_versions WHERE skill_id=? ORDER BY number DESC",
                (sid,),
            ):
                record = version(con, v["id"])
                p = record["packet"]
                r = p["report"]
                versions.append(
                    dict(
                        id=v["id"],
                        release_id=f"{row['resource_id']}@{record['number']}",
                        number=record["number"],
                        body=p["body"],
                        project=p["project"],
                        wiki=p["wiki"],
                        revision=record["wiki_revision"],
                        published_at=record["published_at"],
                        feedback=observations.get(v["id"]),
                        activity=links.get(v["id"], []),
                        validation={name: dict(total=len(rows), passed=sum(bool(x["candidate"]) for x in rows))
                                    for name, rows in r["checks"].items()},
                        report={k: r[k] for k in ("before", "after", "options")},
                        available=[]
                        if record["revoked"]
                        else [k for k in ("project_wiki", "raw") if p[k]],
                    )
                )
            stats = one(
                con,
                """SELECT count(distinct b.project_id) projects,
                count(distinct CASE WHEN p.task_id IS NOT NULL THEN b.project_id END) pinned_projects
                FROM market_bindings b JOIN market_versions v ON v.id=b.version_id
                LEFT JOIN task_skill_pins p ON p.candidate_id=b.candidate_id WHERE v.skill_id=?""",
                sid,
            )
            items.append(
                dict(
                    id=sid,
                    resource_id=row["resource_id"],
                    title=row["title"],
                    versions=versions,
                    wiki=wiki,
                    **stats,
                )
            )
        return items


@pk.atomic_write
def bind_group(pid, actor, choices):
    if len({x.version_id for x in choices}) != len(choices):
        raise pk.KnowledgeError("同一版本请只选择一次")
    return [bind(pid, x.version_id, actor, x) for x in choices]


@pk.atomic_write
def bind(pid, vid, actor, body, *, rollback=False):
    con = pk._connect()
    v = version(con, vid)
    p = v["packet"]
    if v["state"] != "live" or (body.enable and not rollback and v["current_version"] != vid):
        raise pk.Conflict("市场版本已变化，请刷新")
    if rollback and not con.execute(
        """SELECT 1 FROM market_bindings b JOIN market_versions prev ON prev.id=b.version_id
        JOIN market_versions cur ON cur.skill_id=prev.skill_id AND cur.number>prev.number
        WHERE b.project_id=? AND prev.id=? AND cur.id=?""", (pid,vid,body.replace)
    ).fetchone():
        raise pk.Conflict("仅能回滚到本项目曾启用的更早版本")
    for kind in set(body.refs):
        if v["revoked"] or not p[kind]:
            raise pk.Conflict("引用材料不可用")
        con.execute(
            "INSERT OR IGNORE INTO market_references VALUES(?,?,?,?,?)",
            (pid, vid, kind, actor, pk._now()),
        )
    if not body.enable:
        return dict(enabled=False)
    existing = wiki_skill.current(con, pid, p["title"])
    if rollback and not existing:
        raise pk.Conflict("请刷新项目当前版本")
    if existing:
        old = binding(con, existing["id"])
        if not old or old["skill_id"] != v["skill_id"]:
            raise pk.Conflict("存在同名本地技能，不能自动覆盖")
        if old["id"] == vid:
            return dict(enabled=True, id=existing["id"])
        if body.replace != old["id"]:
            raise pk.Conflict("升级前请确认当前绑定版本")
        con.execute(
            "UPDATE wiki_skill_trials SET active=0 WHERE candidate_id=?",
            (existing["id"],),
        )
    prior = con.execute(
        "SELECT candidate_id FROM market_bindings WHERE project_id=? AND version_id=?",
        (pid, vid),
    ).fetchone()
    if prior:
        con.execute("UPDATE wiki_skill_trials SET active=1 WHERE candidate_id=?", (prior[0],))
        pk._append_wiki_log(pid, "skill", vid, actor=actor,
                            detail=("回滚" if rollback else "重新启用") + f" v{v['number']}")
        return dict(enabled=True, id=prior[0])
    # Local mirror contains only released content and public checks. Project
    # pins keep their original candidate IDs, even after a newer release.
    cid = pk._new_id("cand")
    now = pk._now()
    con.execute(
        """INSERT INTO knowledge_candidates(id,project_id,target_resource_type,title,abstract,
        status,proposed_by,reviewed_by,created_at,reviewed_at) VALUES(?,?,'skill',?,?,'accepted',?,'market',?,?)""",
        (cid, pid, p["title"], p["wiki"], actor, now, now),
    )
    cases = p["report"]["checks"]["fixed"]
    snapshot = dict(
        body=p["body"],
        digest=pk._digest(p["body"]),
        sources={},
        cases=[x["case"] for x in cases],
        baseline_id=None,
        baseline_digest=pk._digest(""),
    )
    con.execute(
        "INSERT INTO wiki_skill_trials VALUES(?,?,?,1)",
        (
            cid,
            dump(snapshot),
            dump(
                dict(
                    before=p["report"]["before"],
                    after=p["report"]["after"],
                    cases=cases,
                )
            ),
        ),
    )
    con.execute(
        "INSERT INTO market_bindings VALUES(?,?,?,?,?)", (cid, pid, vid, actor, now)
    )
    return dict(enabled=True, id=cid)


def references(con, pid):
    out = []
    for row in con.execute(
        "SELECT * FROM market_references WHERE project_id=? ORDER BY created_at DESC",
        (pid,),
    ):
        v = version(con, row["version_id"])
        p = v["packet"]
        out.append(
            dict(
                version_id=v["id"],
                number=v["number"],
                kind=row["kind"],
                title=p["title"],
                project=p["project"],
                revoked=bool(v["revoked"]),
                updated=v["current_version"] != v["id"],
                text="" if v["revoked"] else p[row["kind"]],
            )
        )
    return out


@pk.atomic_write
def revoke(pid, vid, actor):
    con = pk._connect()
    if version(con, vid)["project_id"] != pid:
        raise pk.Forbidden("仅来源项目可以撤回共享材料")
    con.execute(
        "INSERT OR IGNORE INTO market_revocations VALUES(?,?,?)",
        (vid, actor, pk._now()),
    )
    return dict(revoked=True)


@pk.atomic_write
def cite(pid, page_id, vid, kind, revision, actor):
    con = pk._connect()
    page = pk.get_wiki_page(page_id)
    if page["project_id"] != pid or page["revision"] != revision:
        raise pk.Conflict("请核对当前项目页面版本")
    if not any(
        r["version_id"] == vid and r["kind"] == kind and not r["revoked"]
        for r in references(con, pid)
    ):
        raise pk.Conflict("材料未引入或已撤回")
    con.execute(
        "INSERT OR IGNORE INTO market_citations VALUES(?,?,?,?,?)",
        (page_id, revision, vid, kind, actor),
    )
    return dict(cited=True)


def current_rule(con, pid, refs):
    row = con.execute(
        "SELECT * FROM market_rules WHERE project_id=? ORDER BY revision DESC LIMIT 1",
        (pid,),
    ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["sources"] = json.loads(row["sources"])
    active = {(r["version_id"], r["kind"]) for r in refs if not r["revoked"]}
    result["valid"] = bool(row["rule"]) and all(
        (s["version_id"], s["kind"]) in active for s in result["sources"]
    )
    if not result["valid"]:
        result["rule"] = ""
    return result


@pk.atomic_write
def set_rule(pid, body, actor):
    con = pk._connect()
    refs = references(con, pid)
    current = current_rule(con, pid, refs)
    if body.revision != (current["revision"] if current else 0):
        raise pk.Conflict("采用规则已更新，请刷新后重新核对")
    active = {(r["version_id"], r["kind"]) for r in refs if not r["revoked"]}
    selected = sorted({(s.version_id, s.kind) for s in body.sources})
    if not active.issuperset(selected):
        raise pk.Conflict("请核对引用版本和授权状态")
    rule = clean(body.rule)
    if not rule:
        raise pk.KnowledgeError("请填写本项目最终采用的规则")
    sources = [dict(version_id=v, kind=k) for v, k in selected]
    con.execute(
        "INSERT INTO market_rules VALUES(?,?,?,?,?,?)",
        (pid, body.revision + 1, dump(sources), rule, actor, pk._now()),
    )
    return current_rule(con, pid, refs)


@pk.atomic_write
def drop(pid, body, actor):
    con = pk._connect()
    decision = current_rule(con, pid, references(con, pid))
    con.execute(
        "DELETE FROM market_references WHERE project_id=? AND version_id=? AND kind=?",
        (pid, body.version_id, body.kind),
    )
    # Re-importing an excerpt must not silently restore a discarded decision.
    if (
        decision
        and decision["valid"]
        and dict(version_id=body.version_id, kind=body.kind) in decision["sources"]
    ):
        con.execute(
            "INSERT INTO market_rules VALUES(?,?,?,?,?,?)",
            (
                pid,
                decision["revision"] + 1,
                dump(decision["sources"]),
                "",
                actor,
                pk._now(),
            ),
        )
    return dict(removed=True)


def project_state(pid):
    with closing(pk._connect()) as con:
        submissions = [
            dict(r)
            for r in con.execute(
                """SELECT m.candidate_id,m.state,m.reason,m.reviewer,m.batch_id,
            v.id version_id,v.number,EXISTS(SELECT 1 FROM market_revocations r WHERE r.version_id=v.id) revoked
            FROM market_submissions m LEFT JOIN market_versions v ON v.candidate_id=m.candidate_id
            WHERE m.project_id=? ORDER BY m.rowid DESC""",
                (pid,),
            )
        ]
        citations = [
            dict(r)
            for r in con.execute(
                """SELECT c.* FROM market_citations c
            JOIN wiki_pages p ON p.id=c.page_id WHERE p.project_id=?""",
                (pid,),
            )
        ]
        bindings = [
            dict(r)
            for r in con.execute(
                """SELECT b.candidate_id,v.id version_id,v.number,v.skill_id,
            t.active FROM market_bindings b JOIN market_versions v ON v.id=b.version_id
            JOIN wiki_skill_trials t ON t.candidate_id=b.candidate_id WHERE b.project_id=?""",
                (pid,),
            )
        ]
        used = {}
        for version_id,task_id in con.execute("SELECT DISTINCT version_id,task_id FROM skill_uses WHERE project_id=?",(pid,)):
            used.setdefault(version_id,[]).append(task_id)
        for item in bindings:
            item["used_tasks"]=used.get(item["version_id"],[])
        notes = [
            n
            for row in con.execute(
                "SELECT result FROM market_batches WHERE project_id=? ORDER BY rowid DESC LIMIT 5",
                (pid,),
            )
            for n in json.loads(row[0])["notes"]
        ]
        refs = references(con, pid)
        return dict(
            decision=current_rule(con, pid, refs),
            matches=recommend(con, pid),
            notes=notes,
            submissions=submissions,
            citations=citations,
            bindings=bindings,
            refs=refs,
        )
