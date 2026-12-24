"""Skill-owned Wiki topics and evidence, separate from project documents."""

from contextlib import closing
import json
import project_knowledge as pk
import skill_market as market
import skill_maintainer


def skill(con, sid):
    return market.one(
        con, "SELECT * FROM market_skills WHERE id=? AND state='live'", sid
    )


def evidence(con, sid, user):
    # A platform role never grants access to a project's local evidence.
    rows = con.execute(
        """
        SELECT e.id,e.version_id,e.created_at,v.number,e.raw_id,e.exit_code,
               e.category,t.id task_id,coalesce(t.title,r.summary) title,r.project_id,p.name
        FROM skill_evidence e JOIN skill_records z ON z.id=e.id JOIN market_versions v ON v.id=e.version_id
        LEFT JOIN raw_sources r ON r.id=e.raw_id
        LEFT JOIN project_tasks t ON t.id=r.task_id AND t.project_id=r.project_id
        LEFT JOIN projects p ON p.id=r.project_id
        LEFT JOIN share_members m ON m.project_id=p.id AND m.username=?
        WHERE v.skill_id=? AND m.role IN ('owner','reviewer')
        ORDER BY e.created_at DESC,e.rowid DESC""",
        (user, sid),
    )
    return [dict(r) for r in rows]


def validations(con, sid):
    return [
        dict(
            number=r["number"],
            checks=market.version(con, r["id"])["packet"]["report"]["checks"],
        )
        for r in con.execute(
            "SELECT id,number FROM market_versions WHERE skill_id=? ORDER BY number DESC",
            (sid,),
        )
    ]


def notes(con, sid, user, admin, visible):
    result = []
    for row in con.execute(
        """
        SELECT n.*,v.number FROM grounded_notes n JOIN market_versions v ON v.id=n.version_id
        WHERE n.skill_id=? AND (n.state='approved' OR n.author=? OR ?)
        ORDER BY n.sequence DESC""",
        (sid, user, admin),
    ):
        item = dict(row)
        item.pop("sequence", None)
        ids = json.loads(item["evidence"])
        item["evidence"] = [i for i in ids if i in visible]
        item["automatic"] = row["author"] == skill_maintainer.AGENT
        item["citations"] = {
            k: "R" + str(i) for i, k in enumerate(ids, 1) if k in visible
        }
        item["restricted"] = len(ids) - len(item["evidence"])
        if item["automatic"]:
            item["checks"] = [
                dict(r)
                for r in con.execute(
                    """
                SELECT 'R'||(j.key+1) ref,v.number,e.exit_code=0 passed
                FROM json_each(?) j JOIN skill_evidence e ON e.id=j.value
                JOIN market_versions v ON v.id=e.version_id ORDER BY j.key""",
                    (row["evidence"],),
                )
            ]
        item["can_review"] = (
            admin and row["author"] != user and row["state"] == "pending"
        )
        item["revision"] = row["base_revision"] + 1
        result.append(item)
    return result


def discovery_counts(con,sid,user):
    # Count unique tasks, never rank search impressions as execution evidence.
    return [dict(row) for row in con.execute("""
        WITH events AS (
          SELECT v.number,t.id task_id,s.outcome,b.candidate_id,
            EXISTS(SELECT 1 FROM json_each(s.fetched) f WHERE f.value=b.candidate_id) fetched,
            EXISTS(SELECT 1 FROM skill_boundaries k WHERE k.task_id=t.id
              AND json_extract(k.decision,'$.receipt')=s.id
              AND json_extract(k.decision,'$.selected[0].id')=b.candidate_id) applied
          FROM skill_searches s JOIN project_tasks t ON t.id=s.task_id
          JOIN share_members m ON m.project_id=t.project_id AND m.username=? AND m.role IN ('owner','reviewer')
          JOIN json_each(s.decision,'$.selected') h
          JOIN market_bindings b ON b.project_id=t.project_id AND b.candidate_id=json_extract(h.value,'$.id')
          JOIN market_versions v ON v.id=b.version_id WHERE v.skill_id=?)
        SELECT number,count(distinct task_id) hits,count(distinct case when fetched then task_id end) reads,
               count(distinct case when applied then task_id end) uses,
               count(distinct case when outcome='skip' then task_id end) skips
        FROM events GROUP BY number ORDER BY number DESC""",(user,sid))]


def space(sid, user, admin):
    with closing(pk._connect()) as con:
        con.execute("BEGIN")
        s = skill(con, sid)
        raw = evidence(con, sid, user)
        items = notes(con, sid, user, admin, {r["id"] for r in raw})
        roles = con.execute(
            """SELECT 1 FROM market_bindings b JOIN market_versions v ON v.id=b.version_id
             JOIN share_members m ON m.project_id=b.project_id
             WHERE v.skill_id=? AND m.username=? AND m.role IN ('owner','reviewer')""",
            (sid, user),
        ).fetchone()
        return dict(
            title=s["title"],
            discovery=discovery_counts(con,sid,user),
            raw=raw,
            notes=items,
            validations=validations(con, sid),
            can_write=bool(roles),
        )


def latest(con, sid, topic):
    return con.execute(
        """SELECT coalesce(max(base_revision)+1,0) FROM skill_notes
        WHERE skill_id=? AND topic=? AND state='approved'""",
        (sid, topic),
    ).fetchone()[0]


@pk.atomic_write
def propose(sid, user, data):
    con = pk._connect()
    s = skill(con, sid)
    if not con.execute(
        """SELECT 1 FROM market_bindings b JOIN market_versions v ON v.id=b.version_id
        JOIN share_members m ON m.project_id=b.project_id
        WHERE v.skill_id=? AND m.username=? AND m.role IN ('owner','reviewer')""",
        (sid, user),
    ).fetchone():
        raise pk.Forbidden("仅关联项目的负责人或审核人可提交技能经验")
    topic, body = market.clean(data.topic), market.clean(data.body)
    if topic == skill_maintainer.TOPIC:
        raise pk.Conflict("自动维护主题由智能体按使用证据更新，请另建人工主题")
    if not topic or not body or not data.confirmed:
        raise pk.KnowledgeError("请确认主题与正文可向团队公开")
    if (
        s["current_version"] != data.version_id
        or latest(con, sid, topic) != data.base_revision
    ):
        raise pk.Conflict("技能或 Wiki 已变化，请刷新对照")
    ids = list(dict.fromkeys(data.evidence))
    if not set(ids) <= {r["id"] for r in evidence(con, sid, user)}:
        raise pk.Forbidden("证据不属于该技能或不可访问")
    key = pk._new_id("note")
    con.execute(
        """INSERT INTO skill_notes
        (id,skill_id,version_id,topic,base_revision,body,evidence,author,created_at)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            key,
            sid,
            data.version_id,
            topic,
            data.base_revision,
            body,
            json.dumps(ids),
            user,
            pk._now(),
        ),
    )
    return dict(id=key, state="pending")


@pk.atomic_write
def decide(sid, key, user, data):
    con = pk._connect()
    s = skill(con, sid)
    n = market.one(con, "SELECT * FROM skill_notes WHERE id=? AND skill_id=?", key, sid)
    if n["author"] == user:
        raise pk.Forbidden("请由另一位管理员审核")
    if n["state"] != "pending":
        raise pk.Conflict("提案已处理")
    if data.approve and (
        not skill_maintainer.valid(con, key)
        or not con.execute("SELECT 1 FROM grounded_notes WHERE id=?", (key,)).fetchone()
    ):
        raise pk.Conflict("使用证据或来源授权已变化，请重新核对")
    if data.approve and (
        s["current_version"] != n["version_id"]
        or latest(con, sid, n["topic"]) != n["base_revision"]
    ):
        raise pk.Conflict("版本已变化，请退回后按最新版修订")
    if not data.approve and not data.reason.strip():
        raise pk.KnowledgeError("退回需要填写意见")
    state = "approved" if data.approve else "rejected"
    con.execute(
        "UPDATE skill_notes SET state=?,reviewer=?,decided_at=?,reason=? WHERE id=?",
        (state, user, pk._now(), data.reason.strip(), key),
    )
    return dict(state=state)


def context(con, cid):
    # Approved, version-compatible knowledge only. No project raw or unreviewed text.
    b = market.binding(con, cid)
    if not b:
        return []
    return [
        dict(r)
        for r in con.execute(
            """
        SELECT n.topic,CASE WHEN n.topic=? THEN n.body ELSE substr(n.body,1,900) END body,
               n.base_revision+1 revision,v.number
        FROM grounded_notes n JOIN market_versions v ON v.id=n.version_id
        WHERE n.state='approved' AND n.skill_id=? AND v.number<=?
          AND NOT EXISTS (SELECT 1 FROM grounded_notes x JOIN market_versions y ON y.id=x.version_id
              WHERE x.skill_id=n.skill_id AND x.topic=n.topic AND x.state='approved'
              AND x.base_revision>n.base_revision AND y.number<=?)
        ORDER BY (n.topic=?) DESC,n.decided_at DESC,n.sequence DESC LIMIT 6""",
            (
                skill_maintainer.TOPIC,
                b["skill_id"],
                b["number"],
                b["number"],
                skill_maintainer.TOPIC,
            ),
        )
    ]


@pk.atomic_write
def associate(pid, actor, body):
    con = pk._connect()
    link = market.one(
        con,
        """SELECT v.skill_id FROM market_bindings b
        JOIN market_versions v ON v.id=b.version_id
        WHERE b.project_id=? AND b.version_id=?""",
        pid,
        body.version_id,
    )
    for key in set(body.raw_ids):
        if not con.execute(
            """SELECT 1 FROM raw_sources r JOIN skill_uses u
            ON u.task_id=r.task_id AND u.project_id=r.project_id
            WHERE r.id=? AND r.project_id=? AND r.source_type='human_document' AND u.version_id=?""",
            (key, pid, body.version_id),
        ).fetchone():
            raise pk.Conflict("文档必须来自实际使用该版本并留有检查回执的同一工作任务")
        previous = con.execute(
            "SELECT category FROM skill_evidence WHERE raw_id=? AND version_id=?",
            (key, body.version_id),
        ).fetchone()
        if previous:
            if previous[0] != body.category:
                raise pk.Conflict("该文档在此版本已有不同标记，请补充新资料")
            continue
        con.execute(
            """INSERT INTO skill_evidence
            (id,version_id,raw_id,created_at,category,actor) VALUES(?,?,?,?,?,?)""",
            (
                pk._new_id("example"),
                body.version_id,
                key,
                pk._now(),
                body.category,
                actor,
            ),
        )
    return link
