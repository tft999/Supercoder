"""Enterprise discovery metadata, independent of document read permission."""

from typing import Literal
from fastapi import APIRouter
from pydantic import Field
import db
import market_review as market
import library as kb
from library import Input, User, require, rows
import library_resources as res
import project_knowledge as pk
import space_model as spaces

router = APIRouter(prefix="/desk/catalog")


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS kb_listings(
      id TEXT PRIMARY KEY, library TEXT UNIQUE NOT NULL, title TEXT, description TEXT,
      tags TEXT, example TEXT, live INTEGER, revision INTEGER, actor TEXT, updated TEXT);
    CREATE TABLE IF NOT EXISTS kb_listing_stars(
      username TEXT, listing TEXT, PRIMARY KEY(username,listing));
    CREATE TABLE IF NOT EXISTS kb_access_requests(
      id TEXT PRIMARY KEY, listing TEXT, target TEXT, applicant TEXT, reason TEXT,
      state TEXT, sponsor TEXT, reviewer TEXT, comment TEXT, created TEXT, updated TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS kb_pending_access ON kb_access_requests(listing,target)
      WHERE state IN ('suggested','pending');
    CREATE INDEX IF NOT EXISTS kb_target_access ON kb_access_requests(target,state);
    """)


class Listing(Input):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    tags: str = Field(default="", max_length=80)
    example: str = Field(default="", max_length=180)
    revision: int = Field(ge=0)


class Application(Input):
    target: str = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=300)
    revision: int


class Decision(Input):
    action: Literal["submit", "approve", "reject", "withdraw"]
    comment: str = Field(default="", max_length=200)


class Project(Input):
    project: str = Field(min_length=1)


def listing(c, key):
    return require(
        c.execute(
            """SELECT p.*,l.team FROM kb_listings p
    JOIN kb_libraries l ON l.id=p.library WHERE p.id=? AND p.live=1""",
            (key,),
        ).fetchone(),
        "资源未上架",
        404,
    )


def close_requests(c, lid, reason, actor):
    c.execute(
        """UPDATE kb_access_requests SET state='closed',comment=?,reviewer=?,updated=?
       WHERE listing IN (SELECT id FROM kb_listings WHERE library=?) AND state IN ('suggested','pending')""",
        (reason, actor, db._now(), lid),
    )


def manage(c, lid, user):
    book = kb.access(c, lid, user, ["lead"])
    require(book["kind"] == "shared", "私人知识库不能上架")
    return book


@router.get("/manage/{lid}")
def current(lid: str, user=User):
    with db._cursor() as c:
        manage(c, lid, user)
        result = rows(c, "SELECT * FROM kb_listings WHERE library=?", lid)
        return dict(
            result[0] if result else {}, review=market.latest(c, "library", lid)
        )


@router.post("/publish/{lid}")
def publish(lid: str, body: Listing, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        book = manage(c, lid, user)
        require(book["options"]["allow_share"], "请先允许跨空间共享")
        old = c.execute("SELECT * FROM kb_listings WHERE library=?", (lid,)).fetchone()
        require(
            body.revision == (old["revision"] if old else 0),
            "介绍已被修改，请刷新",
            409,
        )
        key = old["id"] if old else pk._new_id("listing")
        before = (
            {k: old[k] for k in ("title", "description", "tags", "example")}
            if old and old["live"]
            else None
        )
        rid = market.record(
            c,
            "library",
            lid,
            book["team"],
            body.title,
            body.revision + 1,
            body.revision if before else 0,
            user,
            dict(candidate=body.model_dump(), before=before, key=key),
        )
        return dict(id=key, review=rid)


def release(c, lid, body, user, key):
    book = manage(c, lid, user)
    require(book["options"]["allow_share"], "已停止共享", 409)
    old = c.execute("SELECT * FROM kb_listings WHERE library=?", (lid,)).fetchone()
    require((old["revision"] if old else 0) == body.revision, "介绍已变更", 409)
    if old:
        close_requests(c, lid, "上架介绍变更，请重新申请", user)
    c.execute(
        """INSERT INTO kb_listings VALUES(?,?,?,?,?,?,1,?,?,?)
     ON CONFLICT(library) DO UPDATE SET title=excluded.title,description=excluded.description,
     tags=excluded.tags,example=excluded.example,live=1,revision=excluded.revision,
     actor=excluded.actor,updated=excluded.updated""",
        (
            key,
            lid,
            body.title,
            body.description,
            body.tags,
            body.example,
            body.revision + 1,
            user,
            db._now(),
        ),
    )
    return dict(id=key)


@router.post("/unpublish/{lid}/{revision}")
def unpublish(lid: str, revision: int, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        book = manage(c, lid, user)
        require(
            c.execute(
                "UPDATE kb_listings SET live=0,revision=revision+1,actor=?,updated=? WHERE library=? AND live=1 AND revision=?",
                (user, db._now(), lid, revision),
            ).rowcount,
            "资源状态已变化，请刷新",
            409,
        )
        market.cancel(c, "library", lid, user, "团队已下架")
        title = c.execute(
            "SELECT title FROM kb_listings WHERE library=?", (lid,)
        ).fetchone()[0]
        market.record(
            c, "library", lid, book["team"], title, revision, 0, user, state="removed"
        )
        close_requests(c, lid, "资源已下架", user)
        return dict(ok=True)


@router.get("")
def browse(user=User, unified: bool = False):
    with db._cursor() as c:
        c.execute("BEGIN")
        # Explicit allowlist. Never include a library's own description or item metadata.
        items = rows(
            c,
            """SELECT p.id,i.resource_id,p.title,p.description,p.tags,p.example,p.revision,p.updated,
        t.name owner,l.team,p.library, s.listing IS NOT NULL starred FROM kb_listings p
        JOIN kb_libraries l ON p.library=l.id JOIN kb_teams t ON l.team=t.id
        JOIN resource_identities i ON i.source='knowledge' AND i.source_id=l.id
        LEFT JOIN kb_listing_stars s ON s.listing=p.id AND s.username=?
        WHERE p.live=1 ORDER BY p.updated DESC,p.rowid DESC""",
            user,
        )
        allowed = {b["id"] for b in kb.visible(c, user)}
        for i in items:
            if i["library"] not in allowed:
                i.pop("library")
        requests = rows(
            c,
            """SELECT r.*,p.title,p.live,l.team,t.name destination,a.name owner,
          g.library IS NOT NULL granted
          FROM kb_access_requests r JOIN kb_listings p ON p.id=r.listing
          JOIN kb_libraries l ON l.id=p.library JOIN kb_teams t ON t.id=r.target
          JOIN kb_teams a ON a.id=l.team
          LEFT JOIN kb_grants g ON g.library=p.library AND g.team=r.target
          WHERE r.applicant=? OR EXISTS(SELECT 1 FROM kb_members m WHERE m.username=? AND m.role='lead'
          AND (m.team=r.target OR (m.team=l.team AND r.sponsor IS NOT NULL)))
          ORDER BY r.updated DESC,r.rowid DESC""",
            user,
            user,
        )
        # Only the owning space's leads see submission status and suspension reasons.
        managed = rows(
            c,
            """SELECT l.team,l.id,l.name,b.reason,r.state FROM kb_libraries l
            JOIN kb_members m ON m.team=l.team AND m.role='lead' AND m.username=?
            JOIN kb_spaces s ON s.id=l.team AND s.kind='shared'
            LEFT JOIN market_blocks b ON b.kind='library' AND b.resource=l.id
            LEFT JOIN market_reviews r ON r.rowid=(SELECT max(rowid) FROM market_reviews WHERE kind='library' AND resource=l.id)""",
            user,
        )
        result = dict(items=items, requests=requests, managed=managed)
        if unified:
            from team_skills import directory

            result["resources"] = [
                dict(
                    i,
                    kind="knowledge",
                    version=i["revision"],
                    listing_revision=i["revision"],
                    source="knowledge",
                    resource_type="knowledge",
                    release_id=None,
                )
                for i in items
            ] + [
                dict(i, title=i["name"], tags=" ".join(i.get("tags", [])))
                for i in directory(c, user, market=True)
            ]
        return result


@router.post("/{key}/star")
def star(key: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        listing(c, key)
        if not c.execute(
            "DELETE FROM kb_listing_stars WHERE username=? AND listing=?", (user, key)
        ).rowcount:
            c.execute("INSERT INTO kb_listing_stars VALUES(?,?)", (user, key))
        return dict(ok=True)


def membership(c, team, user):
    return require(
        c.execute(
            "SELECT role FROM kb_members WHERE team=? AND username=? AND role IN ('member','lead')",
            (team, user),
        ).fetchone(),
        "仅当前空间成员及负责人可申请",
    )[0]


@router.post("/{key}/request")
def apply(key: str, body: Application, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        p = listing(c, key)
        require(body.revision == p["revision"], "上架信息已变更，请重新核对", 409)
        kb.shared(c, body.target)
        require(body.target != p["team"], "不能申请本空间资源", 422)
        role = membership(c, body.target, user)
        require(
            not c.execute(
                "SELECT 1 FROM kb_grants WHERE team=? AND library=?",
                (body.target, p["library"]),
            ).fetchone(),
            "该空间已获得授权",
            409,
        )
        rid = pk._new_id("access")
        now = db._now()
        sponsor = user if role == "lead" else None
        require(
            c.execute(
                """INSERT OR IGNORE INTO kb_access_requests VALUES(?,?,?,?,?,?,?,NULL,'',?,?)""",
                (
                    rid,
                    key,
                    body.target,
                    user,
                    body.reason,
                    "pending" if sponsor else "suggested",
                    sponsor,
                    now,
                    now,
                ),
            ).rowcount,
            "该空间已有未完成的申请",
            409,
        )
        return dict(id=rid)


@router.post("/decide/{rid}")
def decide(rid: str, body: Decision, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        r = require(
            c.execute("SELECT * FROM kb_access_requests WHERE id=?", (rid,)).fetchone(),
            "申请不存在",
            404,
        )
        require(r["state"] in ("pending", "suggested"), "申请已处理", 409)
        p = listing(c, r["listing"])
        target = r["target"]
        suggested = r["state"] == "suggested"
        action = body.action
        if action == "withdraw":
            require(user == r["applicant"])
            state = "withdrawn"
        else:
            kb.lead(c, target if suggested else p["team"], user)
            if action == "reject":
                state = "rejected"
            else:
                membership(c, target, r["applicant"])
                require(res.options(c, p["library"])["allow_share"], "该库已关闭共享")
                if suggested:
                    require(action == "submit", "请由目标空间确认申请", 409)
                    c.execute(
                        "UPDATE kb_access_requests SET sponsor=?,state='pending',updated=? WHERE id=?",
                        (user, db._now(), rid),
                    )
                    return dict(ok=True)
                require(action == "approve", "等待资源方审批", 409)
                kb.lead(c, target, r["sponsor"])
                require(
                    not c.execute(
                        "SELECT 1 FROM kb_grants WHERE library=? AND team=?",
                        (p["library"], target),
                    ).fetchone(),
                    "已经授权",
                    409,
                )
                kb.grant_library(c, p["library"], target, "reader", user)
                state = "approved"
        c.execute(
            "UPDATE kb_access_requests SET state=?,reviewer=?,comment=?,updated=? WHERE id=?",
            (state, user, body.comment, db._now(), rid),
        )
        return dict(ok=True)


@router.post("/{key}/attach")
def attach(key: str, body: Project, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        lid = listing(c, key)["library"]
        b = kb.access(c, lid, user)
        require(b["options"]["agent"], "该知识库仅支持网页阅读")
        require(spaces.tool_flags(c, user, body.project)["search"], "请先开启项目检索")
        c.execute(
            "INSERT OR IGNORE INTO kb_context_books VALUES(?,?)", (body.project, lid)
        )
        return dict(id=body.project)
