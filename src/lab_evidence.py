"""Read historical frozen events only after both project and contributor opt-in."""

import json
from hashlib import sha256
from time import time
from uuid import uuid4

from library import require
from task_trace import KINDS, redact

TTL = 30 * 86400


def digest(*items):
    return sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def epoch(c, team, user):
    member = c.execute(
        """SELECT 1 FROM kb_members WHERE team=? AND username=? AND role IN ('lead','member')
        AND username NOT IN (SELECT username FROM disabled_accounts)""",
        (team, user),
    ).fetchone()
    if not member:
        return None
    return c.execute(
        """SELECT coalesce(max(rowid),0) FROM desk_audit WHERE target=? AND action='空间成员变更'
        AND detail IN (?,?)""",
        (team, user + " · viewer", user + " · remove"),
    ).fetchone()[0]


SOURCES = """SELECT p.id,p.name,s.actor,s.consent_id FROM projects p
 JOIN learning_settings s ON s.project_id=p.id
 JOIN share_members m ON m.project_id=p.id AND m.username=s.actor AND m.role='owner'
 WHERE p.status='active' AND s.consent_id!=''"""


def expire(c, team):
    now = int(time())
    for table in ("contributions", "grants"):
        if c.execute(
            f"SELECT 1 FROM {table} WHERE team=? AND expires<=?", (team, now)
        ).fetchone():
            c.execute(f"DELETE FROM {table} WHERE team=? AND expires<=?", (team, now))
    for g in c.execute("SELECT * FROM grants WHERE team=?", (team,)).fetchall():
        if (
            epoch(c, team, g["actor"]) != g["epoch"]
            or not c.execute(
                SOURCES + " AND p.id=? AND s.actor=? AND s.consent_id=?",
                (g["project"], g["actor"], g["consent"]),
            ).fetchone()
        ):
            clear(c, team, g["project"])


def clear(c, team, project):
    for table in ("grants", "contributions"):
        c.execute(f"DELETE FROM {table} WHERE team=? AND project=?", (team, project))


def source(c, state, user, key, enabled):
    team = state["team"]
    require(state["atoms"])
    if enabled:
        row = require(
            c.execute(SOURCES + " AND p.id=? AND s.actor=?", (key, user)).fetchone()
        )
        require(
            not c.execute(
                "SELECT 1 FROM grants WHERE team=? AND project=?", (team, key)
            ).fetchone(),
            "来源已授权",
            409,
        )
        c.execute(
            "INSERT INTO grants VALUES(?,?,?,?,?,?)",
            (
                team,
                key,
                user,
                row["consent_id"],
                epoch(c, team, user),
                int(time()) + TTL,
            ),
        )
    else:
        row = require(
            next(
                (
                    g
                    for g in c.execute("SELECT * FROM grants WHERE team=?", (team,))
                    if digest(team, g["project"]) == key
                ),
                None,
            )
        )
        require(user == row["actor"] or state["role"] == "lead")
        clear(c, team, row["project"])


TASKS = """ FROM grants g JOIN learning_jobs j ON j.project_id=g.project AND j.consent_id=g.consent
 JOIN project_tasks t ON t.id=j.task_id AND t.project_id=g.project
 JOIN share_members m ON m.project_id=g.project AND m.username=t.owner AND m.role IN ('owner','member')
 JOIN task_consolidations f ON f.task_id=t.id AND f.status!='excluded'
 WHERE g.team=? AND t.owner=? AND t.task_kind='work' AND t.status='done' AND json_valid(f.packet)
 AND json_extract(f.packet,'$.task_id')=t.id AND json_extract(f.packet,'$.project_id')=t.project_id
 AND json_array_length(f.packet,'$.events')>0"""


def personal(c, state, user):
    team = state["team"]
    grants = {
        g["project"]: g for g in c.execute("SELECT * FROM grants WHERE team=?", (team,))
    }
    state["sources"] = [
        dict(id=r["id"], name=r["name"])
        for r in c.execute(SOURCES + " AND s.actor=?", (user,))
        if r["id"] not in grants
    ]
    state["grants"] = [
        dict(
            key=digest(team, p),
            name=c.execute("SELECT name FROM projects WHERE id=?", (p,)).fetchone()[0]
            if g["actor"] == user
            else "授权来源 " + digest(team, p)[:8],
            expires=g["expires"],
        )
        for p, g in grants.items()
        if g["actor"] == user or state["role"] == "lead"
    ]
    state["tasks"] = [
        dict(r)
        for r in c.execute(
            "SELECT t.id,t.title" + TASKS + " ORDER BY t.rowid DESC", (team, user)
        )
    ]
    state["mine"] = [
        r[0]
        for r in c.execute(
            "SELECT task FROM contributions WHERE team=? AND actor=?", (team, user)
        )
    ]


def frozen(c, team, user, task):
    row = c.execute(
        "SELECT t.project_id,t.title,f.packet,g.expires" + TASKS + " AND t.id=?",
        (team, user, task),
    ).fetchone()
    if not row:
        return
    packet = json.loads(row["packet"])
    events = packet["events"]
    actual = c.execute(
        """SELECT e.raw_id,e.kind,e.exit_code FROM task_events e JOIN raw_sources r
        ON r.id=e.raw_id AND r.task_id=e.task_id WHERE e.task_id=? AND r.project_id=? ORDER BY e.rowid""",
        (task, row["project_id"]),
    ).fetchall()
    if len(events) != len(actual) or any(
        not isinstance(e, dict)
        or not isinstance(e.get("kind"), str)
        or e.get("kind") not in KINDS
        or not isinstance(e.get("check", ""), str)
        or (e.get("raw_id"), e["kind"], e.get("exit_code")) != tuple(a)
        for e, a in zip(events, actual)
    ):
        return
    cuts = {0, len(events)} | {i for i, e in enumerate(events) if e["kind"] == "input"}
    boundaries = packet.get("boundaries", [])
    for b in boundaries if isinstance(boundaries, list) else []:
        if (
            isinstance(b, dict)
            and type(b.get("event_count")) is int
            and 0 < b["event_count"] < len(events)
        ):
            cuts.add(b["event_count"])
    return dict(
        snapshot=digest(row["packet"]),
        title=row["title"],
        project=row["project_id"],
        expires=row["expires"],
        events=events,
        cuts=sorted(cuts),
    )


def preview(c, state, user, task):
    require(state["atoms"] and state["role"] != "viewer")
    team = state["team"]
    r = require(frozen(c, team, user, task), "任务未授权或缺少可核验的冻结记录", 404)
    old = c.execute(
        "SELECT destination,segments FROM contributions WHERE team=? AND task=? AND actor=? AND snapshot=?",
        (team, task, user, r["snapshot"]),
    ).fetchone()
    cuts = r["cuts"]
    return dict(
        title=r["title"],
        previous_grant=json.loads(old[1]).get("model_grant", "") if old else "",
        snapshot=r["snapshot"],
        events=[dict(kind=e["kind"], code=e.get("exit_code")) for e in r["events"]],
        destination=old[0] if old and old[0] in state["destinations"] else "",
        segments=[
            {k: v for k, v in item.items() if k != "refs"}
            for item in json.loads(old[1])["items"]
        ]
        if old
        else [
            dict(start=a + 1, end=b, topic="", method="", condition="", target="")
            for a, b in zip(cuts, cuts[1:])
        ],
    )


def consent(c, project):
    return c.execute(
        "SELECT consent FROM skill_learning WHERE project_id=?", (project,)
    ).fetchone()


def submit(c, state, user, body):
    team = state["team"]
    require(
        state["atoms"]
        and (not body.destination or body.destination in state["destinations"])
    )
    row = require(frozen(c, team, user, body.task), "来源不可用", 404)
    require(row["snapshot"] == body.snapshot, "冻结记录已变化", 409)
    last = 0
    valid_targets = {t["key"] for t in targets(c, team)}
    for item in body.segments:
        require(
            last < item.start <= item.end <= len(row["events"]),
            "请按顺序填写不重叠的有效区间",
            422,
        )
        last = item.end
        for text in (item.topic, item.method, item.condition):
            require(redact(text) == text, "请移除敏感信息", 422)
        require(
            not item.target or item.target in valid_targets,
            "目标版本不可用",
            422,
        )
    previous = c.execute(
        "SELECT actor FROM contributions WHERE team=? AND task=?", (team, body.task)
    ).fetchone()
    require(not previous or previous[0] == user)
    skill = consent(c, row["project"])
    payload = dict(
        extractor=1,
        model_grant=body.model_grant,
        submission=uuid4().hex if body.model_grant else "",
        items=[
            dict(
                i.model_dump(),
                refs=[e["raw_id"] for e in row["events"][i.start - 1 : i.end]],
            )
            for i in body.segments
        ],
        skill=skill[0] if skill else None,
    )
    c.execute(
        "INSERT OR REPLACE INTO contributions VALUES(?,?,?,?,?,?,?,?,?)",
        (
            team,
            body.task,
            row["project"],
            user,
            epoch(c, team, user),
            body.destination,
            row["snapshot"],
            json.dumps(payload),
            row["expires"],
        ),
    )


def targets(c, team):
    return [
        dict(
            key=digest(team, r["resource_id"], r["version"]),
            name=r["name"],
            version=r["version"],
        )
        for r in c.execute(
            "SELECT resource_id,name,version FROM policy_releases WHERE team=? AND kind='skill' AND version=current",
            (team,),
        )
    ]
