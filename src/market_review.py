"""Enterprise publication decisions. Only public metadata is reviewed for libraries."""

import json
from typing import Literal
from fastapi import APIRouter
from pydantic import Field
import db
import library as kb
from library import Input, User, require, rows
from project_knowledge import _new_id

router = APIRouter(prefix="/desk/market")
Kind = Literal["skill", "library"]


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS market_reviews(
      id TEXT PRIMARY KEY,kind TEXT,resource TEXT,team TEXT,title TEXT,version INTEGER,
      previous INTEGER,payload TEXT,applicant TEXT,state TEXT,reviewer TEXT,comment TEXT,created TEXT,updated TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS market_one_pending ON market_reviews(kind,resource) WHERE state='pending';
    CREATE INDEX IF NOT EXISTS market_history ON market_reviews(kind,resource);
    CREATE TABLE IF NOT EXISTS market_blocks(kind TEXT,resource TEXT,reason TEXT,PRIMARY KEY(kind,resource));
    """)


def admin(c, user):
    return bool(
        c.execute(
            "SELECT 1 FROM users WHERE username=? AND role='admin'", (user,)
        ).fetchone()
    )


def blocked(c, kind, key):
    return bool(
        c.execute(
            "SELECT 1 FROM market_blocks WHERE kind=? AND resource=?", (kind, key)
        ).fetchone()
    )


def latest(c, kind, key):
    found = rows(
        c,
        "SELECT * FROM market_reviews WHERE kind=? AND resource=? ORDER BY rowid DESC LIMIT 1",
        kind,
        key,
    )
    if found:
        item = found[0]
        item["payload"] = json.loads(item["payload"])
        return item


def record(
    c,
    kind,
    key,
    team,
    title,
    version,
    previous,
    user,
    payload=None,
    state="pending",
    comment="",
):
    if state == "pending":
        require(not blocked(c, kind, key), "已被管理员禁用", 409)
        require(
            not c.execute(
                "SELECT 1 FROM market_reviews WHERE kind=? AND resource=? AND state='pending'",
                (kind, key),
            ).fetchone(),
            "已有待审核申请",
            409,
        )
    rid = _new_id("review")
    now = db._now()
    c.execute(
        "INSERT INTO market_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            rid,
            kind,
            key,
            team,
            title,
            version,
            previous,
            json.dumps(payload or {}, ensure_ascii=False),
            user,
            state,
            "" if state == "pending" else user,
            comment,
            now,
            now,
        ),
    )
    return rid


def cancel(c, kind, key, user, reason):
    c.execute(
        """UPDATE market_reviews SET state='withdrawn',reviewer=?,comment=?,updated=?
    WHERE kind=? AND resource=? AND state='pending'""",
        (user, reason, db._now(), kind, key),
    )


def inventory(c):
    return rows(
        c,
        """SELECT 'skill' kind,s.resource_kind,s.id resource,s.team,s.name title,s.listed version,s.revision,
        t.name owner,b.reason,(SELECT count(DISTINCT username) FROM policy_selections x WHERE x.skill=s.id) impact
        FROM desk_skills s JOIN kb_teams t ON t.id=s.team
        LEFT JOIN market_blocks b ON b.kind='skill' AND b.resource=s.id
        WHERE s.listed>0 OR b.resource IS NOT NULL OR EXISTS(SELECT 1 FROM market_reviews r WHERE r.kind='skill' AND r.resource=s.id AND r.state IN ('removed','approved'))
        UNION ALL SELECT 'library','knowledge',p.library,l.team,p.title,CASE WHEN p.live THEN p.revision ELSE 0 END,p.revision,t.name,b.reason,
        (SELECT count(*) FROM kb_grants g WHERE g.library=p.library)
        FROM kb_listings p JOIN kb_libraries l ON l.id=p.library JOIN kb_teams t ON t.id=l.team
        LEFT JOIN market_blocks b ON b.kind='library' AND b.resource=p.library""",
    )


@router.get("")
def queue(user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        require(admin(c, user))
        reviews = rows(
            c,
            """SELECT r.*,t.name owner,(SELECT resource_kind FROM desk_skills WHERE id=r.resource) resource_kind FROM market_reviews r JOIN kb_teams t ON r.team=t.id ORDER BY r.updated DESC,r.rowid DESC""",
        )
        for r in reviews:
            r["payload"] = json.loads(r["payload"])
        return dict(reviews=reviews, resources=inventory(c))


def version_data(c, key, version):
    if not version:
        return None
    entry = dict(
        require(
            c.execute(
                "SELECT content,files,note,author,publisher FROM desk_skill_versions WHERE skill=? AND version=?",
                (key, version),
            ).fetchone(),
            "版本不存在",
            404,
        )
    )
    entry["files"] = json.loads(entry["files"] or "{}")
    return entry


@router.get("/review/{rid}")
def details(rid: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        require(admin(c, user))
        r = require(
            c.execute("SELECT * FROM market_reviews WHERE id=?", (rid,)).fetchone(),
            "审核记录不存在",
            404,
        )
        if r["kind"] == "library":
            return json.loads(r["payload"])
        return dict(
            candidate=version_data(c, r["resource"], r["version"]),
            before=version_data(c, r["resource"], r["previous"]),
        )


class Decision(Input):
    action: Literal["approve", "reject", "withdraw"]
    comment: str = Field(default="", max_length=400)


@router.post("/review/{rid}")
def decide(rid: str, body: Decision, user=User):
    import team_skills as skills
    import library_catalog as catalog

    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        r = require(
            c.execute("SELECT * FROM market_reviews WHERE id=?", (rid,)).fetchone(),
            "审核记录不存在",
            404,
        )
        if body.action == "withdraw":
            kb.lead(c, r["team"], user)
        else:
            require(admin(c, user))
            require(r["applicant"] != user, "不能审批自己的上架申请")
        require(r["state"] == "pending", "申请已处理，请刷新", 409)
        key = r["resource"]
        if body.action == "reject":
            require(body.comment, "请填写退回原因", 422)
        if body.action == "approve":
            kb.lead(c, r["team"], r["applicant"])
            require(not blocked(c, r["kind"], key), "资源已禁用", 409)
            if r["kind"] == "skill":
                require(
                    c.execute(
                        """UPDATE desk_skills SET listed=current, revision=revision+1,updated=?
                    WHERE id=? AND current=? AND listed=? AND current>0""",
                        (db._now(), key, r["version"], r["previous"]),
                    ).rowcount,
                    "版本已变化，请重新申请",
                    409,
                )
                skills.event(c, key, "list", user, r["version"])
                skills.prune(c, r["team"])
            else:
                data = json.loads(r["payload"])
                catalog.release(
                    c,
                    key,
                    catalog.Listing(**data["candidate"]),
                    r["applicant"],
                    data["key"],
                )
        state = {"approve": "approved", "reject": "rejected", "withdraw": "withdrawn"}[
            body.action
        ]
        c.execute(
            "UPDATE market_reviews SET state=?,reviewer=?,comment=?,updated=? WHERE id=?",
            (state, user, body.comment, db._now(), rid),
        )
        return dict(ok=True)


class Control(Input):
    action: Literal["remove", "block", "unlock"]
    revision: int
    comment: str = Field(min_length=1, max_length=400)


@router.post("/control/{kind}/{key}")
def control(kind: Kind, key: str, body: Control, user=User):
    import team_skills as skills
    import library_catalog as catalog

    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(admin(c, user))
        i = require(
            next(
                (i for i in inventory(c) if i["kind"] == kind and i["resource"] == key),
                None,
            ),
            "未找到资源",
            404,
        )
        require(i["revision"] == body.revision, "资源已变化，请刷新", 409)
        require((body.action == "unlock") == bool(i["reason"]), "禁用状态已变化", 409)
        if body.action == "remove":
            require(i["version"], "已经下架", 409)
        if body.action == "block":
            c.execute(
                "INSERT INTO market_blocks VALUES(?,?,?)", (kind, key, body.comment)
            )
        if body.action == "unlock":
            c.execute(
                "DELETE FROM market_blocks WHERE kind=? AND resource=?", (kind, key)
            )
        cancel(c, kind, key, user, "管理员变更了分发状态")
        state = {"remove": "removed", "block": "blocked", "unlock": "unlocked"}[
            body.action
        ]
        if kind == "skill":
            c.execute(
                "UPDATE desk_skills SET listed=0,revision=revision+1,updated=? WHERE id=?",
                (db._now(), key),
            )
            if body.action == "block":
                c.execute("DELETE FROM desk_skill_choices WHERE skill=?", (key,))
            skills.prune(c, i["team"])
            skills.event(c, key, state, user, i["version"], body.comment)
        else:
            c.execute(
                "UPDATE kb_listings SET live=0,revision=revision+1,actor=?,updated=? WHERE library=?",
                (user, db._now(), key),
            )
            catalog.close_requests(c, key, "管理员已停止分发", user)
        record(
            c,
            kind,
            key,
            i["team"],
            i["title"],
            i["version"],
            0,
            user,
            state=state,
            comment=body.comment,
        )
        return dict(ok=True)
