"""Instance administration. No raw tokens, prompts, or user files in audit records."""

import secrets
import sqlite3
from pathlib import Path
from contextlib import closing
from typing import Literal
from fastapi import APIRouter
from pydantic import Field, BaseModel
import db
import library as kb
import knowledge_cloud as cloud
from library import Input, User, require, rows
from market_review import admin

router = APIRouter(prefix="/desk/admin")


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS disabled_accounts(username TEXT PRIMARY KEY,actor TEXT,updated TEXT);
    CREATE TABLE IF NOT EXISTS desk_audit(actor TEXT,action TEXT,target TEXT,detail TEXT,created TEXT);
    CREATE TABLE IF NOT EXISTS desk_limits(id INTEGER PRIMARY KEY,cap INTEGER,off INTEGER);
    INSERT OR IGNORE INTO desk_limits VALUES(1,0,0);
    CREATE TABLE IF NOT EXISTS desk_usage(day TEXT,model TEXT,calls INTEGER DEFAULT 0,tokens INTEGER DEFAULT 0,failures INTEGER DEFAULT 0,PRIMARY KEY(day,model));
    """)


def audit(c, user, action, target, detail=""):
    c.execute(
        "INSERT INTO desk_audit VALUES(?,?,?,?,?)",
        (user, action, target, detail, db._now()),
    )


def folder():
    root = Path(db.DB_PATH).parent
    return (
        root.parent / "desk-backups" / root.name
        if root.parent.name == ".runtime"
        else root / "desk-backups"
    )


@router.get("")
def overview(user=User):
    with db._cursor() as c:
        require(admin(c, user))
        accounts = rows(
            c,
            """SELECT u.username,u.role,d.updated disabled,
            (SELECT count(*) FROM api_tokens t WHERE t.username=u.username AND revoked=0) devices,
            (SELECT max(last_used_at) FROM api_tokens t WHERE t.username=u.username) seen
            FROM users u LEFT JOIN disabled_accounts d ON d.username=u.username ORDER BY u.username""",
        )
        spaces = rows(
            c,
            """SELECT s.id,t.name,s.owner,m.username,m.role FROM kb_spaces s JOIN kb_members m ON s.id=m.team
         JOIN kb_teams t ON t.id=s.id WHERE s.kind='shared'""",
        )
        return dict(
            accounts=accounts,
            spaces=spaces,
            audit=rows(
                c,
                """SELECT * FROM (SELECT actor,action,target,detail,created FROM desk_audit UNION ALL
            SELECT coalesce(nullif(reviewer,''),applicant),'市场 · '||state,title,applicant,updated FROM market_reviews
            UNION ALL SELECT e.actor,s.resource_kind||' · '||e.action,s.name,'v'||e.version,e.created FROM desk_skill_events e JOIN desk_skills s ON s.id=e.skill)
            ORDER BY created DESC LIMIT 300""",
            ),
            limits=dict(c.execute("SELECT * FROM desk_limits").fetchone()),
            cloud=bool(cloud.credential()),
            models=list(cloud.MODELS) + [cloud.CHAT, cloud.RANK],
            usage=rows(c, "SELECT * FROM desk_usage ORDER BY day DESC LIMIT 90"),
            today=db._now()[:10],
            backups=sorted([p.name for p in folder().glob("*.db")], reverse=True)[:10],
            jobs=rows(
                c,
                """SELECT j.library,j.kind,j.updated,j.attempt,t.name owner FROM kb_jobs j JOIN kb_libraries l ON j.library=l.id JOIN kb_spaces s ON s.id=l.team
            JOIN kb_teams t ON s.id=t.id WHERE s.kind='shared' AND j.state='failed' AND NOT EXISTS(SELECT 1 FROM market_blocks b WHERE b.resource=j.library)""",
            ),
        )


class Account(BaseModel):
    username: str = Field(min_length=1, max_length=60, pattern=r"^[\w.@-]+$")
    password: str = Field(min_length=10, max_length=256)


@router.post("/create")
def create(body: Account, user=User):
    with db._cursor() as c:
        require(admin(c, user))
        salt = secrets.token_hex(16)
        hashed = db._make_password_hash(body.password, salt)
        c.execute("BEGIN IMMEDIATE")
        require(admin(c, user))
        require(
            c.execute(
                "INSERT OR IGNORE INTO users VALUES(?,?,?,'user')",
                (body.username, salt, hashed),
            ).rowcount,
            "账号已存在",
            409,
        )
        audit(c, user, "创建账号", body.username)
        return dict(ok=True)


class Action(Input):
    action: Literal["revoke", "disable", "restore", "promote", "demote"]
    username: str
    transfer: dict[str, str] = Field(default_factory=dict)
    reason: str = Field(min_length=1, max_length=200)


@router.post("/account")
def account(body: Action, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        name, op = body.username, body.action
        require(admin(c, user) and user != name)
        require(c.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone())
        disabled = c.execute(
            "SELECT 1 FROM disabled_accounts WHERE username=?", (name,)
        ).fetchone()
        require(bool(disabled) == (op == "restore"), "账号状态已变化", 409)
        if op == "disable":
            for (team,) in c.execute(
                "SELECT id FROM kb_spaces WHERE kind='shared' AND owner=?", (name,)
            ).fetchall():
                target = body.transfer.get(team)
                require(
                    target
                    and target != name
                    and c.execute(
                        "SELECT 1 FROM kb_members WHERE team=? AND username=? AND username NOT IN (SELECT username FROM disabled_accounts)",
                        (team, target),
                    ).fetchone(),
                    "请为每个空间指定在职成员接手",
                    409,
                )
                kb.change_role(c, team, target, "lead", user)
                c.execute("UPDATE kb_spaces SET owner=? WHERE id=?", (target, team))
                audit(c, user, "交接空间", team, name + " → " + target)
            for (team,) in c.execute(
                "SELECT team FROM kb_members JOIN kb_spaces ON id=team WHERE username=? AND kind='shared'",
                (name,),
            ).fetchall():
                kb.change_role(c, team, name, "remove", user)
                c.execute(
                    "UPDATE desk_feedback SET handler='',state='open',revision=revision+1 WHERE team=? AND handler=? AND state='working'",
                    (team, name),
                )
            c.execute(
                "DELETE FROM kb_requests WHERE username=? OR sender=?", (name, name)
            )
            c.execute("DELETE FROM environment_choices WHERE context IN (SELECT id FROM kb_contexts WHERE username=?)",(name,))
            c.execute("DELETE FROM desk_assistant_defaults WHERE context IN (SELECT id FROM kb_contexts WHERE username=?)",(name,))
            c.execute("DELETE FROM desk_skill_choices WHERE username=?", (name,))
            c.execute("DELETE FROM desk_skill_updates WHERE username=?", (name,))
            c.execute(
                "INSERT INTO disabled_accounts VALUES(?,?,?)", (name, user, db._now())
            )
            c.execute("UPDATE users SET role='user' WHERE username=?", (name,))
        elif op == "restore":
            c.execute("DELETE FROM disabled_accounts WHERE username=?", (name,))
        elif op in ("promote", "demote"):
            c.execute(
                "UPDATE users SET role=? WHERE username=?",
                ("admin" if op == "promote" else "user", name),
            )
        c.execute("UPDATE api_tokens SET revoked=1 WHERE username=?", (name,))
        audit(
            c,
            user,
            dict(
                disable="停用账号",
                restore="恢复账号",
                revoke="退出全部设备",
                promote="设为管理员",
                demote="移除管理员",
            )[op],
            name,
            body.reason,
        )
        return dict(ok=True)


class Limit(Input):
    cap: int = Field(ge=0, le=1000000)
    off: bool


@router.post("/limits")
def limits(body: Limit, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(admin(c, user))
        c.execute("UPDATE desk_limits SET cap=?,off=?", (body.cap, body.off))
        audit(
            c,
            user,
            "调整云端调用",
            "SiliconFlow",
            "暂停" if body.off else f"每天 {body.cap or '不限'} 次",
        )
        return dict(ok=True)


@router.post("/retry/{lid}/{kind}")
def retry(lid: str, kind: Literal["index", "wiki"], user=User):
    import library_maintenance as jobs

    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(admin(c, user))
        require(
            c.execute(
                """SELECT 1 FROM kb_jobs j JOIN kb_libraries l ON l.id=j.library JOIN kb_spaces s ON s.id=l.team
            WHERE j.library=? AND j.kind=? AND j.state='failed' AND s.kind='shared' AND NOT EXISTS(SELECT 1 FROM market_blocks WHERE resource=j.library)""",
                (lid, kind),
            ).fetchone(),
            "任务已变化",
            409,
        )
        jobs.enqueue(c, lid, kind)
        audit(c, user, "重试 " + kind, lid)
        return dict(ok=True)


@router.post("/backup")
def backup(user=User):
    with db._cursor() as c:
        require(admin(c, user))
        path = folder()
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = (
            db._now().replace(":", "").replace(" ", "-")
            + "-"
            + secrets.token_hex(4)
            + ".db"
        )
        tmp = path / (name + ".part")
        try:
            with closing(sqlite3.connect(tmp)) as other:
                c.backup(other)
                require(
                    other.execute("PRAGMA quick_check").fetchone()[0] == "ok",
                    "完整性校验失败",
                    500,
                )
            tmp.replace(path / name)
        finally:
            tmp.unlink(missing_ok=True)
        audit(c, user, "创建数据库备份", name)
        return dict(name=name)
