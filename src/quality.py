"""Versioned feedback for the desk and the local assistant."""

import json
from typing import Literal
from fastapi import APIRouter
from pydantic import Field, BaseModel
import db
import library as kb
from library import Input, User, rows, require
from project_knowledge import _new_id

router = APIRouter(prefix="/desk/quality")


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS desk_feedback(
      id TEXT PRIMARY KEY,team TEXT,kind TEXT,resource TEXT,library TEXT,title TEXT,version INTEGER,
      reporter TEXT,category TEXT,note TEXT,state TEXT,answer TEXT,handler TEXT,revision INTEGER,updated TEXT);
    CREATE INDEX IF NOT EXISTS feedback_team ON desk_feedback(team,state);
    CREATE INDEX IF NOT EXISTS feedback_user ON desk_feedback(reporter,updated);
    CREATE TABLE IF NOT EXISTS harness_feedback(
      feedback TEXT NOT NULL,turn_ref TEXT NOT NULL,created TEXT NOT NULL,
      PRIMARY KEY(feedback,turn_ref));
    CREATE TABLE IF NOT EXISTS feedback_steps(ticket TEXT,actor TEXT,action TEXT,note TEXT,created TEXT);
    CREATE TABLE IF NOT EXISTS quality_checks(item TEXT PRIMARY KEY,version INTEGER,actor TEXT,checked TEXT);
    """)


class Feedback(Input):
    turn_ref: str = Field(default="", pattern="^([a-f0-9]{20})?$")
    kind: Literal["skill", "doc", "wiki", "library"]
    resource: str
    version: int = Field(ge=0)
    category: Literal["helpful", "used", "error", "missing", "suggest"]
    note: str = Field(default="", max_length=600)


def resource(c, user, kind, key, version):
    if kind == "skill":
        import team_skills
        import market_review

        s = team_skills.lookup(c, key)
        role = team_skills.member(c, s["team"], user)
        require(
            s["current"]
            and not market_review.blocked(c, "skill", key)
            and (role or s["listed"] == version)
        )
        require(
            c.execute(
                "SELECT 1 FROM desk_skill_versions WHERE skill=? AND version=?",
                (key, version),
            ).fetchone(),
            "版本已失效",
            409,
        )
        return s["team"], "", s["name"]
    if kind == "library":
        b = kb.access(c, key, user)
        return b["team"], key, b["name"]
    row = require(
        c.execute(
            "SELECT * FROM kb_items WHERE id=? AND kind=?", (key, kind)
        ).fetchone()
    )
    b = kb.access(c, row["library"], user)
    require(0 < version <= row["version"], "无效版本", 409)
    return b["team"], b["id"], row["title"]


def linked(c, key, ref):
    if ref:
        c.execute(
            "INSERT OR IGNORE INTO harness_feedback VALUES(?,?,?)",
            (key, ref, db._now()),
        )
    return dict(id=key)


@router.post("")
def send(body: Feedback, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        team, lid, title = resource(c, user, body.kind, body.resource, body.version)
        positive = body.category in ("helpful", "used")
        if not positive:
            require(body.note, "请填写具体问题", 422)
        if positive:
            prior = c.execute(
                """SELECT id FROM desk_feedback WHERE resource=? AND version=? AND reporter=? AND category=?""",
                (body.resource, body.version, user, body.category),
            ).fetchone()
            if prior:
                return linked(c, prior[0], body.turn_ref)
        key = _new_id("feedback")
        c.execute(
            "INSERT INTO desk_feedback VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                team,
                body.kind,
                body.resource,
                lid,
                title,
                body.version,
                user,
                body.category,
                body.note,
                "closed" if positive else "open",
                "",
                "",
                1,
                db._now(),
            ),
        )
        return linked(c, key, body.turn_ref)


def manager(c, user, row):
    return bool(
        c.execute(
            """SELECT 1 FROM kb_members m WHERE m.team=? AND m.username=? AND
      (m.role='lead' OR (m.role='member' AND EXISTS (SELECT 1 FROM desk_skills s WHERE s.id=? AND s.maintainer=m.username AND s.team=m.team)))""",
            (row["team"], user, row["resource"]),
        ).fetchone()
    )


def inbox(c, user):
    result = rows(
        c,
        """SELECT f.*,t.name owner,(SELECT turn_ref FROM harness_feedback WHERE feedback=f.id LIMIT 1) turn_ref FROM desk_feedback f JOIN kb_teams t ON t.id=f.team
        LEFT JOIN kb_members m ON m.team=f.team AND m.username=?
        LEFT JOIN desk_skills s ON s.id=f.resource
        WHERE (f.reporter=? OR m.role='lead' OR (m.role='member' AND s.maintainer=?))
        AND f.category NOT IN ('used','helpful') ORDER BY f.updated DESC""",
        user,
        user,
        user,
    )
    for r in result:
        r["manage"] = manager(c, user, r)
        r["mine"] = r["reporter"] == user
        r["history"] = rows(
            c, "SELECT * FROM feedback_steps WHERE ticket=? ORDER BY rowid", r["id"]
        )
        if r["kind"] == "skill":
            r["current"] = (
                c.execute(
                    "SELECT current FROM desk_skills WHERE id=?", (r["resource"],)
                ).fetchone()[0]
                if r["manage"]
                else None
            )
        elif r["kind"] != "library" and r["manage"]:
            r["current"] = c.execute(
                "SELECT max(version) FROM kb_items WHERE id=?", (r["resource"],)
            ).fetchone()[0]
    return result


@router.get("")
def queue(user=User):
    with db._cursor() as c:
        return inbox(c, user)


class Step(Input):
    action: Literal["take", "resolve", "confirm", "reopen"]
    revision: int
    note: str = Field(default="", max_length=600)


@router.post("/ticket/{key}")
def transition(key: str, body: Step, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        r = require(
            c.execute("SELECT * FROM desk_feedback WHERE id=?", (key,)).fetchone()
        )
        op = body.action
        handler = op in ("take", "resolve")
        require(manager(c, user, r) if handler else r["reporter"] == user)
        target = {
            "take": "working",
            "resolve": "verify",
            "confirm": "closed",
            "reopen": "open",
        }[op]
        require(
            r["revision"] == body.revision
            and (
                r["state"] == "open"
                if op == "take"
                else r["state"] in ("open", "working")
                if op == "resolve"
                else r["state"] == "verify"
            ),
            "反馈状态已变化，请刷新",
            409,
        )
        if op in ("resolve", "reopen"):
            require(body.note, "请说明处理结果或仍存在的问题", 422)
        c.execute(
            "UPDATE desk_feedback SET state=?,handler=?,answer=?,revision=revision+1,updated=? WHERE id=?",
            (
                target,
                user if handler else r["handler"],
                body.note if op == "resolve" else r["answer"],
                db._now(),
                key,
            ),
        )
        c.execute(
            "INSERT INTO feedback_steps VALUES(?,?,?,?,?)",
            (key, user, op, body.note, db._now()),
        )
        return dict(ok=True)


@router.get("/health/{lid}")
def health(lid: str, user=User):
    with db._cursor() as c:
        kb.access(c, lid, user, ["lead"])
        stale = []
        for row in rows(
            c,
            """SELECT i.id,i.title,i.version,e.basis FROM kb_items i
              LEFT JOIN kb_evidence e ON i.id=e.item AND e.version=i.version
              WHERE i.library=? AND i.kind='wiki'""",
            lid,
        ):
            refs = json.loads(row.pop("basis") or "[]")
            changed = [
                ref["title"]
                for ref in refs
                if not c.execute(
                    "SELECT 1 FROM kb_items WHERE library=? AND id=? AND version=?",
                    (lid, ref["id"], ref["version"]),
                ).fetchone()
            ]
            if changed or not refs:
                stale.append(
                    dict(
                        row,
                        reason="来源已变化 · " + "、".join(changed)
                        if refs
                        else "缺少可核对的来源",
                    )
                )
        old = rows(
            c,
            """SELECT i.id,i.title,i.version,i.updated FROM kb_items i LEFT JOIN quality_checks q ON q.item=i.id AND q.version=i.version
            WHERE i.library=? AND i.kind='doc' AND max(i.updated,coalesce(q.checked,'')) < datetime('now','localtime','-90 days')""",
            lid,
        )
        return dict(
            stale=stale,
            old=old,
            feedback=rows(
                c,
                "SELECT category,state,count(*) total FROM desk_feedback WHERE library=? GROUP BY category,state",
                lid,
            ),
        )


@router.post("/check/{item}/{version}")
def checked(item: str, version: int, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        row = require(
            c.execute(
                "SELECT library FROM kb_items WHERE id=? AND version=? AND kind='doc'",
                (item, version),
            ).fetchone(),
            "文档已更新",
            409,
        )
        kb.access(c, row[0], user, ["lead"])
        c.execute(
            "INSERT OR REPLACE INTO quality_checks VALUES(?,?,?,?)",
            (item, version, user, db._now()),
        )
        return dict(ok=True)


class HarnessCase(BaseModel, extra="forbid"):
    version: int = Field(gt=0)
    turn_ref: str = Field(pattern="^[a-f0-9]{20}$")
    dataset: str = ""
    revision: int = Field(ge=0)
    title: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=100)
    input: str = Field(min_length=1, max_length=5000)
    expected: str = Field(min_length=1, max_length=5000)
    rule: Literal["equals", "contains"]


def harness_team(c, sid, version, user):
    import team_skills

    team, _, _ = resource(c, user, "skill", sid, version)
    require(
        team_skills.member(c, team, user) == "lead",
        "仅来源空间负责人可以直接添加评测用例",
    )
    return team


@router.get("/harness/{sid}")
def harness_options(sid: str, version: int, user=User):
    import skill_datasets as ds

    with db._cursor() as c:
        team = harness_team(c, sid, version, user)
        items = [
            dict(id=r["id"], name=r["name"], revision=r["revision"])
            for r in ds.latest(c, team)
            if sid in json.loads(r["skills"])
        ]
        return dict(team=team, items=items)


@router.post("/harness/{sid}")
def harness_save(sid: str, body: HarnessCase, user=User):
    import skill_datasets as ds

    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        team = harness_team(c, sid, body.version, user)
        if body.dataset:
            old = ds.find(c, team, body.dataset)
            require(
                old["revision"] == body.revision, "评测集已有新版本，请重新选择", 409
            )
            skills = json.loads(old["skills"])
            require(sid in skills, "评测集未关联当前 Skill", 409)
            cases = json.loads(old["cases"])
            require(len(cases) < 100, "评测集已满", 422)
            title, description = old["name"], old["description"]
        else:
            require(body.title.strip() and not body.revision, "请填写新评测集名称", 422)
            title, description, skills, cases = (
                body.title,
                "来自 DeepSeek Harness",
                [sid],
                [],
            )
        cases.append(
            dict(
                name=body.name, input=body.input, expected=body.expected, rule=body.rule
            )
        )
        data = ds.Dataset(
            id=body.dataset,
            revision=body.revision,
            name=title,
            description=description,
            skills=skills,
            cases=cases,
        )
        saved = ds.save_revision(c, team, data, user)
        c.execute(
            "INSERT INTO harness_samples VALUES(?,?,?,?,?)",
            (saved["id"], saved["revision"], sid, body.version, body.turn_ref),
        )
        return dict(saved, team=team)


@router.get("/harness-usage")
def harness_usage(user=User):
    with db._cursor() as c:
        return rows(
            c,
            """SELECT f.title,f.version,h.turn_ref,h.created FROM harness_feedback h
          JOIN desk_feedback f ON f.id=h.feedback
          JOIN policy_releases r ON r.id=f.resource AND r.version=f.version
          WHERE f.reporter=? AND f.category='used' AND f.kind='skill' AND
            (r.listed=f.version OR EXISTS(SELECT 1 FROM kb_members m WHERE m.team=r.team AND m.username=?))
          ORDER BY h.rowid DESC LIMIT 20""",
            user,
            user,
        )
