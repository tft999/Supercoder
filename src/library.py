"""Team libraries. Membership and incoming grants are evaluated on each request."""

import json
import re
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from repository_identity import canonical
import db
import llm
import knowledge_cloud as cloud
import project_knowledge as pk
import sharing
import space_model as spaces
import resource_identity
import resource_policy

import library_resources as res
from library_resources import Document, DEFAULT_PROMPT
from fastapi.responses import Response


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS kb_teams(id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE);
    CREATE TABLE IF NOT EXISTS kb_members(team TEXT, username TEXT, role TEXT, PRIMARY KEY(team,username));
    CREATE INDEX IF NOT EXISTS kb_user ON kb_members(username);
    CREATE TABLE IF NOT EXISTS kb_libraries(id TEXT PRIMARY KEY, team TEXT, name TEXT COLLATE NOCASE,
        prompt TEXT, UNIQUE(team,name));
    CREATE TABLE IF NOT EXISTS kb_grants(library TEXT, team TEXT, PRIMARY KEY(library,team));
    CREATE TABLE IF NOT EXISTS kb_stars(username TEXT, item TEXT, PRIMARY KEY(username,item));
    CREATE TABLE IF NOT EXISTS kb_items(id TEXT PRIMARY KEY, library TEXT, kind TEXT, title TEXT COLLATE NOCASE,
        body TEXT, refs TEXT, version INTEGER, author TEXT, updated TEXT, UNIQUE(library,kind,title));
    CREATE TABLE IF NOT EXISTS kb_history(item TEXT, version INTEGER, body TEXT, refs TEXT,
        author TEXT, updated TEXT, PRIMARY KEY(item,version));
    """)
    spaces.migrate(c)
    res.migrate(c)
    import library_maintenance

    library_maintenance.migrate(c)
    import library_catalog

    library_catalog.migrate(c)
    import team_skills

    team_skills.migrate(c)
    import market_review

    market_review.migrate(c)
    import quality
    import desk_admin
    import skill_assessment
    import skill_trials
    import quality_center

    quality.migrate(c)
    skill_assessment.migrate(c)
    skill_trials.migrate(c)
    quality_center.migrate(c)
    import skill_datasets

    skill_datasets.migrate(c)
    import skill_improvements

    skill_improvements.migrate(c)
    desk_admin.migrate(c)
    import space_ipd

    space_ipd.migrate(c)
    import assistants
    assistants.migrate(c)
    import project_identity
    project_identity.migrate(c)
    resource_identity.migrate(c)
    resource_policy.migrate(c)


def account(request: Request):
    user = sharing.identity(request)
    if not user:
        raise HTTPException(401, "请登录")
    return user


router = APIRouter(prefix="/desk")
User = Depends(account)


def rows(c, sql, *args):
    return [dict(r) for r in c.execute(sql, args)]


def require(value, msg="没有操作权限", status=403):
    if not value:
        raise HTTPException(status, msg)
    return value


def lead(c, team, user):
    require(
        c.execute(
            "SELECT 1 FROM kb_members WHERE team=? AND username=? AND role='lead'",
            (team, user),
        ).fetchone()
    )


def visible(c, user):
    books = rows(
        c,
        """SELECT l.id,l.name,l.team,s.kind,i.resource_id,
        CASE WHEN s.kind='personal' THEN '个人空间' ELSE t.name END AS owner,m.role,
        (SELECT count(*) FROM kb_items WHERE library=l.id AND kind='doc') docs,
        (SELECT count(*) FROM kb_items WHERE library=l.id AND kind='wiki') pages
        FROM kb_libraries l JOIN kb_teams t ON t.id=l.team JOIN kb_spaces s ON s.id=t.id
        JOIN resource_identities i ON i.source='knowledge' AND i.source_id=l.id
        LEFT JOIN kb_members m ON m.team=t.id AND m.username=?
        WHERE EXISTS(SELECT 1 FROM policy_books p JOIN kb_members a ON a.team=p.recipient
        WHERE p.library=l.id AND a.username=?) ORDER BY s.kind,t.name,l.name""",
        user,
        user,
    )
    grants = rows(
        c,
        """SELECT g.team,g.library,CASE WHEN d.permission='contribute' AND m.role!='viewer'
        THEN 'contribute' ELSE 'reader' END permission
        FROM kb_grants g JOIN kb_members m ON m.team=g.team
        LEFT JOIN kb_grant_details d ON d.team=g.team AND d.library=g.library WHERE m.username=?""",
        user,
    )
    by_library = {}
    for grant in grants:
        by_library.setdefault(grant["library"], []).append(grant)
    for b in books:
        b["options"] = res.options(c, b["id"])
        b["via"] = by_library.get(b["id"], [])
        b["direct"] = bool(b["role"])
        if not b["role"] or b["role"] == "viewer":
            b["role"] = (
                "contribute"
                if any(g["permission"] == "contribute" for g in b["via"])
                else b["role"] or "reader"
            )
    return books


def in_space(c, user, books, space_id):
    require(
        c.execute(
            "SELECT 1 FROM kb_members WHERE team=? AND username=?", (space_id, user)
        ).fetchone(),
        "无权访问该空间",
    )
    return [
        b
        for b in books
        if b["team"] == space_id or any(g["team"] == space_id for g in b["via"])
    ]


@router.get("/overview")
def overview(space_id: str = "", opened: str = "", project_id: str = "", user=User):
    with db._cursor() as c:
        books = visible(c, user)
        if space_id:
            books = in_space(c, user, books, space_id)
        ids = [b["id"] for b in books]
        recent, stats, history = [], {}, []
        if ids:
            where = " FROM kb_items WHERE library IN (SELECT value FROM json_each(?))"
            args = json.dumps(ids)
            fields = "SELECT id,library,title,kind,author,updated,version"
            recent = rows(
                c, fields + where + " ORDER BY updated DESC,rowid DESC LIMIT 24", args
            )
            for r in rows(
                c,
                "SELECT library,max(updated) updated" + where + " GROUP BY library",
                args,
            ):
                stats[r["library"]] = dict(updated=r["updated"])
            if opened and not space_id:
                keys = list(dict.fromkeys(opened[:1800].split(",")[:12]))
                items = rows(
                    c,
                    fields + where + " AND id IN (SELECT value FROM json_each(?))",
                    args,
                    json.dumps(keys),
                )
                by_id = {r["id"]: r for r in items}
                history = [by_id[k] for k in keys if k in by_id]
            editors = [
                b["id"]
                for b in books
                if b["options"]["wiki"]
                and (
                    b["role"] == "lead"
                    or (b["role"] == "member" and b["options"]["members_wiki"])
                )
                and (not space_id or b["team"] == space_id)
            ]
            for r in rows(
                c,
                "SELECT library,count(*) n FROM kb_drafts WHERE library IN (SELECT value FROM json_each(?)) GROUP BY library",
                json.dumps(editors),
            ):
                stats.setdefault(r["library"], {})["drafts"] = r["n"]
        outputs = []
        if project_id and not space_id:
            outputs = rows(
                c,
                """
                SELECT id,name,task,version,created FROM work_files WHERE rowid IN (
                    SELECT max(rowid) FROM work_files WHERE username=? AND project=?
                    GROUP BY name,task
                ) ORDER BY rowid DESC LIMIT 4
            """,
                user,
                project_id,
            )
        return dict(recent=recent, opened=history, stats=stats, outputs=outputs)


def access(c, lid, user, roles=None):
    return require(
        next(
            (
                b
                for b in visible(c, user)
                if b["id"] == lid and (roles is None or b["role"] in roles)
            ),
            None,
        )
    )


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Name(Input):
    name: str = Field(min_length=1, max_length=80)


class Target(Input):
    username: str = Field(min_length=1)


class Member(Target):
    role: Literal["lead", "member", "viewer", "remove"]


class Invite(Target):
    role: Literal["member", "viewer"] = "member"


class Decision(Input):
    accept: bool


class Grant(Input):
    team: str
    enabled: bool
    permission: Literal["reader", "contribute"] = "reader"


class Repo(Input):
    repository: str = ""
    _normalize = field_validator("repository")(canonical)


class Recommendation(Repo):
    libraries: list[str]


class Context(Name, Repo):
    space: str | None = None
    project_id: str = ""
    description: str = Field(default="", max_length=240)
    activate: bool = True
    search: bool | None = None
    artifacts: bool | None = None
    id: str = ""
    libraries: list[str]


class Destination(Input):
    library: str
    version: int | None = Field(default=None, ge=1)


class Policy(Input):
    prompt: str = Field(min_length=1, max_length=5000)


class Selection(Input):
    refs: list[str] = Field(min_length=1, max_length=40)


class Topic(Selection):
    title: str = Field(min_length=1, max_length=160)
    version: int = Field(default=0, ge=0)


class Page(Topic):
    source_versions: dict[str, int] | None = None
    body: str = Field(min_length=1, max_length=200000)


@router.get("")
def home(user=User):
    with db._cursor() as c:
        spaces.ensure_personal(c, user, DEFAULT_PROMPT)
        teams = rows(
            c,
            """SELECT s.id,s.kind,s.owner,m.role,
         CASE WHEN s.kind='personal' THEN '个人空间' ELSE t.name END name
         FROM kb_spaces s JOIN kb_teams t ON t.id=s.id JOIN kb_members m ON m.team=t.id
         WHERE m.username=? ORDER BY s.kind,t.name""",
            user,
        )
        import space_ipd

        for t in teams:
            t["space_id"] = t["id"]
            t["projects"] = space_ipd.list_projects(c, t["id"], t["role"])
            t["ipd"] = t["projects"][0] if len(t["projects"]) == 1 else None
            t["members"] = rows(
                c,
                "SELECT username,role FROM kb_members WHERE team=? ORDER BY role,username",
                t["id"],
            )
            t["pending"] = (
                rows(c, "SELECT * FROM kb_requests WHERE space=?", t["id"])
                if t["role"] == "lead"
                else []
            )
        inbox = rows(
            c,
            "SELECT r.*,t.name FROM kb_requests r JOIN kb_teams t ON t.id=r.space WHERE username=?",
            user,
        )
        books = visible(c, user)
        recent = []
        stars, mine = [], []
        for b in books:
            stars += rows(
                c,
                """SELECT id,library,title,kind,author,updated FROM kb_items
                JOIN kb_stars ON item=id WHERE username=? AND library=? ORDER BY updated DESC""",
                user,
                b["id"],
            )
            mine += rows(
                c,
                """SELECT id,library,title,kind,author,updated FROM kb_items
                WHERE library=? AND (author=? OR id IN (SELECT item FROM kb_history WHERE author=?))
                ORDER BY updated DESC LIMIT 20""",
                b["id"],
                user,
                user,
            )
            recent += rows(
                c,
                "SELECT id,library,title,kind,author,updated FROM kb_items WHERE library=? ORDER BY updated DESC,rowid DESC LIMIT 8",
                b["id"],
            )
        import quality_center

        quality_work = quality_center.pending(c, user)
        for team in teams:
            team["quality_work"] = quality_work.get(team["id"], [])
            team["pending_capabilities"] = (
                rows(c, """SELECT id,name,revision,resource_kind FROM desk_skills
                    WHERE team=? AND state='pending' ORDER BY updated, id""", team["id"])
                if team["role"] == "lead"
                else []
            )
            team["skill_reviews"] = len(team["pending_capabilities"])
            team["reviews"] = (
                c.execute(
                    """SELECT count(*) FROM kb_access_requests r
             JOIN kb_listings p ON p.id=r.listing JOIN kb_libraries l ON l.id=p.library
             WHERE (r.state='suggested' AND r.target=?) OR (r.state='pending' AND l.team=?)""",
                    (team["id"], team["id"]),
                ).fetchone()[0]
                if team["role"] == "lead"
                else 0
            )
        return dict(
            review_center=True,
            market_admin=bool(
                c.execute(
                    "SELECT 1 FROM users WHERE username=? AND role='admin'", (user,)
                ).fetchone()
            ),
            market_pending=c.execute(
                "SELECT count(*) FROM market_reviews WHERE state='pending' AND EXISTS(SELECT 1 FROM users WHERE username=? AND role='admin')",
                (user,),
            ).fetchone()[0],
            operations=True,
            feedback_pending=c.execute(
                """SELECT count(*) FROM desk_feedback f WHERE
            (f.state='verify' AND reporter=?) OR (f.state IN ('open','working') AND EXISTS (
              SELECT 1 FROM kb_members m LEFT JOIN desk_skills s ON s.id=f.resource WHERE m.team=f.team AND m.username=? AND
              (m.role='lead' OR (m.role='member' AND s.maintainer=m.username))))""",
                (user, user),
            ).fetchone()[0],
            active_skills=resource_policy.defaults(c, user),
            effective_skills=resource_policy.effective(
                c, user, spaces.environment(c, user)["id"]
            ),
            environment_choices=True,
            resource_directory=True,
            resource_discovery=True,
            assistants_enabled=True,
            ipd_enabled=True,
            skills_enabled=True,
            quality_center_enabled=True,
            datasets_enabled=True,
            harness_api_version=2,
            skill_updates=c.execute(
                """SELECT
                (SELECT count(*) FROM desk_skill_updates WHERE username=?) +
                (SELECT count(*) FROM desk_skill_choices x JOIN desk_skills s ON s.id=x.skill
                 JOIN kb_members m ON m.team=s.team AND m.username=x.username
                 WHERE x.username=? AND s.current>x.version)""",
                (user, user),
            ).fetchone()[0],
            catalog_enabled=True,
            user=user,
            defaults=dict(
                operations=True,
                models=cloud.MODELS,
                cloud=bool(cloud.credential()),
                options=res.Options().model_dump(),
                prompt=DEFAULT_PROMPT,
            ),
            spaces=teams,
            inbox=inbox,
            tools=spaces.tool_flags(c, user),
            contexts=spaces.contexts(c, user, books),
            recommendations=spaces.recommendations(c, user, books),
            books=books,
            stars=stars,
            mine=sorted(mine, key=lambda i: i["updated"], reverse=True)[:20],
            recent=sorted(recent, key=lambda i: i["updated"], reverse=True)[:8],
        )


@router.post("/spaces")
@router.post("/teams", include_in_schema=False)
def create_team(body: Name, user=User):
    with db._cursor() as c:
        tid = pk._new_id("space")
        require(
            c.execute(
                "INSERT OR IGNORE INTO kb_teams VALUES(?,?)", (tid, body.name)
            ).rowcount,
            "空间名称已使用",
            409,
        )
        c.execute("INSERT INTO kb_members VALUES(?,?,'lead')", (tid, user))
        c.execute("INSERT INTO kb_spaces VALUES(?,'shared',?)", (tid, user))
        return dict(id=tid)


def shared(c, team):
    return require(
        c.execute(
            "SELECT owner FROM kb_spaces WHERE id=? AND kind='shared'", (team,)
        ).fetchone(),
        "共享空间不存在",
        404,
    )[0]


def new_request(c, team, target, user, kind, role):
    require(
        not c.execute(
            "SELECT 1 FROM kb_members WHERE team=? AND username=?", (team, target)
        ).fetchone(),
        "已经是空间成员",
        409,
    )
    rid = pk._new_id("req")
    require(
        c.execute(
            "INSERT OR IGNORE INTO kb_requests VALUES(?,?,?,?,?,?)",
            (rid, team, target, user, kind, role),
        ).rowcount,
        "已有待处理的邀请或申请",
        409,
    )
    return dict(id=rid)


@router.post("/spaces/{team}/invite")
def invite(team: str, body: Invite, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        lead(c, team, user)
        shared(c, team)
        require(
            c.execute(
                "SELECT 1 FROM users WHERE username=? AND username NOT IN (SELECT username FROM disabled_accounts)",
                (body.username,),
            ).fetchone(),
            "平台账号不存在",
            404,
        )
        return new_request(c, team, body.username, user, "invite", body.role)


@router.post("/spaces/{team}/apply")
def apply_space(team: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        shared(c, team)
        return new_request(c, team, user, user, "apply", "member")


@router.get("/review-center")
def review_center(user=User):
    """Only lead-owned shared libraries and space events, even for platform admins."""
    with db._cursor() as c:
        c.execute("BEGIN")
        teams = [
            r[0]
            for r in c.execute(
                """SELECT m.team FROM kb_members m JOIN kb_spaces s ON s.id=m.team
            WHERE m.username=? AND m.role='lead' AND s.kind='shared'""",
                (user,),
            )
        ]
        require(
            teams
            or c.execute(
                "SELECT 1 FROM users WHERE username=? AND role='admin'", (user,)
            ).fetchone()
        )
        books = [
            b for b in visible(c, user) if b["team"] in teams and b["role"] == "lead"
        ]
        ids = json.dumps([b["id"] for b in books])
        grants = rows(
            c,
            """
            SELECT g.library,t.name recipient,coalesce(d.permission,'reader') permission,d.actor,d.updated
            FROM kb_grants g JOIN kb_teams t ON t.id=g.team
            LEFT JOIN kb_grant_details d ON d.library=g.library AND d.team=g.team
            WHERE g.library IN (SELECT value FROM json_each(?)) ORDER BY d.updated DESC,t.name
        """,
            ids,
        )
        drafts = dict(
            c.execute(
                "SELECT library,count(*) FROM kb_drafts WHERE library IN (SELECT value FROM json_each(?)) GROUP BY library",
                (json.dumps([b["id"] for b in books if b["options"]["wiki"]]),),
            )
        )
        activity = rows(
            c,
            """
            SELECT a.actor,a.action,a.created,a.target,coalesce(t.name,a.detail) detail
            FROM desk_audit a LEFT JOIN kb_teams t ON a.detail=t.id AND a.action IN ('共享知识库','撤销共享')
            WHERE (a.action IN ('空间成员变更','交接空间','批准加入','拒绝加入','接受邀请','拒绝邀请','撤回邀请','撤回申请')
                   AND a.target IN (SELECT value FROM json_each(?)))
               OR (a.action IN ('共享知识库','撤销共享') AND a.target IN (SELECT value FROM json_each(?)))
            ORDER BY a.created DESC,a.rowid DESC LIMIT 100
        """,
            json.dumps(teams),
            ids,
        )
        return dict(grants=grants, drafts=drafts, activity=activity)


@router.post("/requests/{rid}")
def respond(rid: str, body: Decision, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        r = require(
            c.execute("SELECT * FROM kb_requests WHERE id=?", (rid,)).fetchone(),
            "请求已处理",
            409,
        )
        shared(c, r["space"])
        # A sender may withdraw, never accept on behalf of the recipient.
        if body.accept or user != r["username"]:
            if r["kind"] == "apply" or not body.accept:
                lead(c, r["space"], user)
            else:
                require(user == r["username"])
                lead(c, r["space"], r["sender"])
        if body.accept:
            require(
                c.execute(
                    "INSERT OR IGNORE INTO kb_members VALUES(?,?,?)",
                    (r["space"], r["username"], r["role"]),
                ).rowcount,
                "已经是成员",
                409,
            )
        from desk_admin import audit

        if r["kind"] == "apply":
            action = (
                "批准加入"
                if body.accept
                else ("撤回申请" if user == r["username"] else "拒绝加入")
            )
        else:
            action = (
                "接受邀请"
                if body.accept
                else ("拒绝邀请" if user == r["username"] else "撤回邀请")
            )
        audit(c, user, action, r["space"], r["username"] + " · " + r["role"])
        c.execute("DELETE FROM kb_requests WHERE id=?", (rid,))
        return dict(ok=True)


def change_role(c, team, name, role, actor="系统"):
    from desk_admin import audit

    audit(c, actor, "空间成员变更", team, name + " · " + role)
    if role != "lead":
        c.execute(
            """UPDATE market_reviews SET state='withdrawn',comment='申请人已不再是负责人',updated=?
            WHERE team=? AND applicant=? AND state='pending'""",
            (db._now(), team, name),
        )
        c.execute(
            """UPDATE kb_access_requests SET state='closed',updated=?,comment='申请人或负责人权限发生变化'
         WHERE target=? AND state IN ('suggested','pending')
         AND (sponsor=? OR (applicant=? AND ?!='member'))""",
            (db._now(), team, name, name, role),
        )
    if role == "remove":
        c.execute("DELETE FROM kb_members WHERE team=? AND username=?", (team, name))
        spaces.prune(c)
        import team_skills

        team_skills.prune(c, team)
    else:
        c.execute(
            "UPDATE kb_members SET role=? WHERE team=? AND username=?",
            (role, team, name),
        )
    import space_ipd

    space_ipd.prune(c)
    if role != "lead":
        c.execute(
            "DELETE FROM kb_requests WHERE space=? AND sender=? AND kind='invite'",
            (team, name),
        )


@router.post("/spaces/{team}/member")
@router.post("/teams/{team}/member", include_in_schema=False)
def member(team: str, body: Member, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        owner = shared(c, team)
        require(body.username != owner, "请先转让空间所有权", 409)
        existing = require(
            c.execute(
                "SELECT role FROM kb_members WHERE team=? AND username=?",
                (team, body.username),
            ).fetchone(),
            "请先邀请该账号加入",
            404,
        )[0]
        if body.username == user:
            require(body.role == "remove")
        else:
            lead(c, team, user)
            if "lead" in (existing, body.role):
                require(user == owner)
        change_role(c, team, body.username, body.role, user)
        return dict(ok=True)


@router.post("/spaces/{team}/transfer")
def transfer(team: str, body: Target, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(shared(c, team) == user and body.username != user)
        require(
            c.execute(
                "SELECT 1 FROM kb_members WHERE team=? AND username=?",
                (team, body.username),
            ).fetchone(),
            "只能转给已有成员",
            422,
        )
        change_role(c, team, body.username, "lead", user)
        change_role(c, team, user, "member", user)
        c.execute("UPDATE kb_spaces SET owner=? WHERE id=?", (body.username, team))
        return dict(ok=True)


@router.post("/spaces/{team}/libraries")
@router.post("/teams/{team}/libraries", include_in_schema=False)
def create_library(team: str, body: res.Setup, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        lead(c, team, user)
        lid = pk._new_id("lib")
        require(
            c.execute(
                "INSERT OR IGNORE INTO kb_libraries VALUES(?,?,?,?)",
                (lid, team, body.name, body.prompt),
            ).rowcount,
            "该空间已有同名知识库",
            409,
        )
        res.write_options(c, lid, body.options)
        return dict(id=lid, resource_id=resource_identity.lookup(c, "knowledge", lid))


@router.post("/{lid}/settings")
def configure(lid: str, body: res.Setup, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        book = access(c, lid, user, ["lead"])
        require(
            body.options.category == book["options"]["category"],
            "建库后不能更改类型",
            409,
        )
        if not body.options.allow_share:
            import market_review

            market_review.cancel(c, "library", lid, user, "已关闭跨空间共享")
            require(
                not c.execute(
                    "SELECT 1 FROM kb_listings WHERE library=? AND live=1", (lid,)
                ).fetchone(),
                "请先将资源从市场下架",
                409,
            )
            require(
                not c.execute(
                    "SELECT 1 FROM kb_grants WHERE library=?", (lid,)
                ).fetchone(),
                "请先撤销已有共享",
                409,
            )
        require(
            c.execute(
                "UPDATE OR IGNORE kb_libraries SET name=?,prompt=? WHERE id=?",
                (body.name, body.prompt, lid),
            ).rowcount,
            "存在同名知识库",
            409,
        )
        res.write_options(c, lid, body.options)
        return dict(id=lid,resource_id=resource_identity.lookup(c,"knowledge",lid))


def grant_library(c, lid, team, permission, user):
    c.execute("INSERT OR IGNORE INTO kb_grants VALUES(?,?)", (lid, team))
    c.execute(
        "INSERT OR REPLACE INTO kb_grant_details VALUES(?,?,?,?,?)",
        (lid, team, permission, user, db._now()),
    )


@router.post("/{lid}/share")
def share(lid: str, body: Grant, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        b = access(c, lid, user, ["lead"])
        require(b["kind"] == "shared", "个人库不可整体共享，请贡献指定文档", 403)
        t = require(
            c.execute(
                "SELECT t.id FROM kb_teams t JOIN kb_spaces s ON s.id=t.id WHERE t.name=? AND s.kind='shared'",
                (body.team,),
            ).fetchone(),
            "找不到目标共享空间",
            404,
        )[0]
        require(t != b["team"], "不能共享给本空间", 422)
        from desk_admin import audit

        audit(c, user, "共享知识库" if body.enabled else "撤销共享", lid, t)
        if body.enabled:
            require(b["options"]["allow_share"], "本库已禁止共享")
            grant_library(c, lid, t, body.permission, user)
            c.execute(
                """UPDATE kb_access_requests SET state='closed',reviewer=?,comment='已通过空间直接共享',updated=?
             WHERE target=? AND listing IN (SELECT id FROM kb_listings WHERE library=?) AND state IN ('suggested','pending')""",
                (user, db._now(), t, lid),
            )
        else:
            c.execute("DELETE FROM kb_grants WHERE library=? AND team=?", (lid, t))
            c.execute(
                "DELETE FROM kb_grant_details WHERE library=? AND team=?", (lid, t)
            )
            c.execute(
                "DELETE FROM kb_recommendations WHERE library=? AND team=?", (lid, t)
            )
            spaces.prune(c)
        return dict(ok=True)


@router.post("/spaces/{team}/recommend")
def recommend(team: str, body: Recommendation, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        lead(c, team, user)
        require(body.repository, "请填写仓库", 422)
        require(
            c.execute(
                "SELECT 1 FROM kb_spaces WHERE id=? AND kind='shared'", (team,)
            ).fetchone()
        )
        allowed = {
            b["id"]
            for b in visible(c, user)
            if b["options"]["agent"]
            and (b["team"] == team or any(g["team"] == team for g in b["via"]))
        }
        require(set(body.libraries) <= allowed, "只能推荐本空间可用的知识库")
        c.execute(
            "DELETE FROM kb_recommendations WHERE team=? AND repository=?",
            (team, body.repository),
        )
        c.executemany(
            "INSERT INTO kb_recommendations VALUES(?,?,?)",
            [(team, body.repository, k) for k in set(body.libraries)],
        )
        return dict(ok=True)


@router.get("/projects")
def desk_projects(user=User):
    with db._cursor() as c:
        spaces.ensure_personal(c, user, DEFAULT_PROMPT)
        books = visible(c, user)
        return dict(
            user=user,
            projects=spaces.contexts(c, user, books),
            recommendations=spaces.recommendations(c, user, books),
            libraries=[
                dict(id=b["id"], name=b["name"], owner=b["owner"])
                for b in books
                if b["options"]["agent"]
            ],
        )


@router.post("/contexts")
def save_context(body: Context, user=User):
    with db._cursor() as c:
        spaces.ensure_personal(c, user, DEFAULT_PROMPT)
        if not c.in_transaction:
            c.execute("BEGIN IMMEDIATE")
        require(
            set(body.libraries) <= {b["id"] for b in visible(c, user)},
            "包含无权访问的知识库",
        )
        require(
            not c.execute(
                "SELECT 1 FROM kb_contexts WHERE username=? AND name=? AND id<>?",
                (user, body.name, body.id),
            ).fetchone(),
            "工作环境名称已存在",
            409,
        )
        cid = body.id or pk._new_id("ctx")
        if body.activate:
            c.execute("UPDATE kb_contexts SET active=0 WHERE username=?", (user,))
        if body.id:
            require(
                c.execute(
                    "UPDATE kb_contexts SET name=?,active=MAX(active,?) WHERE username=? AND id=?",
                    (body.name, body.activate, user, cid),
                ).rowcount
            )
            c.execute("DELETE FROM kb_context_books WHERE context=?", (cid,))
        else:
            c.execute(
                "INSERT INTO kb_contexts VALUES(?,?,?,?)",
                (cid, user, body.name, body.activate),
            )
        c.executemany(
            "INSERT INTO kb_context_books VALUES(?,?)",
            [(cid, lid) for lid in set(body.libraries)],
        )
        if (
            "repository" in body.model_fields_set
            or "description" in body.model_fields_set
        ):
            c.execute(
                """INSERT INTO kb_project_details VALUES(?,?,?,'') ON CONFLICT(context) DO UPDATE SET
              last_seen=CASE WHEN repository=excluded.repository THEN last_seen ELSE '' END,
              repository=excluded.repository,description=excluded.description""",
                (cid, body.repository, body.description),
            )
        import space_ipd

        require(not body.project_id or body.space, "请选择项目所属空间", 422)
        if body.space is not None:
            row = c.execute(
                "SELECT repository FROM kb_project_details WHERE context=?", (cid,)
            ).fetchone()
            if not body.space and "project_id" not in body.model_fields_set:
                # Old forms send an empty space when the single-project selector
                # cannot represent a multi-project link. Never silently detach it.
                linked = space_ipd.linked(c, user, cid)
                if linked:
                    space_ipd.profile(c, linked["team"])
            space_ipd.attach(
                c, user, cid, body.space, row[0] if row else "", body.project_id
            )
        elif "repository" in body.model_fields_set:
            link = space_ipd.linked(c, user, cid)
            if (
                link
                and body.repository
                and body.repository
                not in space_ipd.profile(c, link["team"], link["project_id"])[
                    "repositories"
                ]
            ):
                space_ipd.attach(c, user, cid, "", "")
        if body.search is not None and body.artifacts is not None:
            c.execute(
                "INSERT OR REPLACE INTO kb_tool_settings VALUES(?,?,?)",
                (cid, body.search, body.artifacts),
            )
        return dict(id=cid, environment_id=cid)


@router.post("/contexts/{cid}/{action}")
def select_context(cid: str, action: Literal["activate", "delete"], user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        r = require(
            c.execute(
                "SELECT active FROM kb_contexts WHERE username=? AND id=?", (user, cid)
            ).fetchone()
        )
        if action == "delete":
            require(not r[0], "请先选择其他默认项目", 409)
            c.execute("DELETE FROM kb_context_books WHERE context=?", (cid,))
            c.execute("DELETE FROM kb_tool_settings WHERE context=?", (cid,))
            c.execute("DELETE FROM kb_project_details WHERE context=?", (cid,))
            c.execute("DELETE FROM managed_links WHERE context=?", (cid,))
            c.execute(
                "DELETE FROM desk_skill_choices WHERE project=? AND username=?",
                (cid, user),
            )
            c.execute(
                "DELETE FROM desk_skill_updates WHERE project=? AND username=?",
                (cid, user),
            )
            c.execute("DELETE FROM kb_contexts WHERE id=?", (cid,))
        else:
            c.execute("UPDATE kb_contexts SET active=0 WHERE username=?", (user,))
            c.execute("UPDATE kb_contexts SET active=1 WHERE id=?", (cid,))
        return dict(ok=True)


@router.get("/context")
def current_context(project_id: str = "", environment_id: str = "", user=User):
    # The historical project_id query parameter here denotes an environment.
    require(
        not (project_id and environment_id and project_id != environment_id),
        "工作环境标识冲突",
        422,
    )
    project_id = environment_id or project_id
    with db._cursor() as c:
        spaces.ensure_personal(c, user, DEFAULT_PROMPT)
        p = spaces.environment(c, user, project_id)
        if project_id:
            c.execute(
                """INSERT INTO kb_project_details VALUES(?,'','',?) ON CONFLICT(context) DO UPDATE SET last_seen=excluded.last_seen""",
                (project_id, db._now()),
            )
        import space_ipd

        return dict(
            environment_id=p["id"],
            ipd=space_ipd.linked(c, user, p["id"]),
            id=p["id"],
            name=p["name"],
            tools=spaces.tool_flags(c, user, p["id"]),
            books=spaces.scoped(c, user, visible(c, user), p["id"]),
        )


@router.post("/{lid}/contribute/{item}")
def contribute(lid: str, item: str, body: Destination, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(access(c, lid, user)["kind"] == "personal")
        target = access(c, body.library, user, ["lead", "member"])
        require(target["kind"] == "shared")
        can_upload(target)
        require(
            target["options"]["category"] == "document"
            and res.options(c, lid)["category"] == "document",
            "请在文档库间贡献原文",
            422,
        )
        src = require(
            c.execute(
                "SELECT title,body,version FROM kb_items WHERE library=? AND id=? AND kind='doc'",
                (lid, item),
            ).fetchone(),
            "只可贡献个人原文",
            422,
        )
        require(
            body.version is None or body.version == src["version"],
            "原文已更新，请重新核对正文后再贡献",
            409,
        )
        key = pk._new_id("doc")
        require(
            c.execute(
                "INSERT OR IGNORE INTO kb_items VALUES(?,?,'doc',?,?,'[]',1,?,?)",
                (key, body.library, src["title"], src["body"], user, db._now()),
            ).rowcount,
            "目标库已有同名文档",
            409,
        )
        c.execute(
            "INSERT INTO kb_contributions VALUES(?,?,?)", (item, body.library, key)
        )
        return dict(id=key)


@router.get("/{lid}/items")
def items(lid: str, user=User):
    with db._cursor() as c:
        b = access(c, lid, user)
        if b["role"] == "lead":
            b["grants"] = rows(
                c,
                "SELECT t.name,coalesce(d.permission,'reader') permission,d.actor,d.updated FROM kb_teams t JOIN kb_grants g ON g.team=t.id LEFT JOIN kb_grant_details d ON d.library=g.library AND d.team=g.team WHERE g.library=?",
                lid,
            )
        if b["role"] == "lead" or (
            b["role"] == "member" and b["options"]["members_wiki"]
        ):
            b["prompt"] = c.execute(
                "SELECT prompt FROM kb_libraries WHERE id=?", (lid,)
            ).fetchone()[0]
            b["provider"] = (
                cloud.WikiClient.name
                if b["options"]["automation"] != "off"
                else provider()
            )
        entries = rows(
            c,
            "SELECT id,library,kind,title,refs,updated,author,version,substr(body,1,120) AS excerpt FROM kb_items WHERE library=? ORDER BY updated DESC,rowid DESC",
            lid,
        )
        for e in entries:
            e.update(res.metadata(c, e["id"]))
            if e["kind"] == "wiki":
                e["source"] = "Wiki"
            if b["options"]["summary"]:
                e["summary"] = e["excerpt"]
            e["refs"] = json.loads(e["refs"])
        return dict(**b, items=entries, reader_revisions=True)


@router.post("/{lid}/star/{item}")
def star(lid: str, item: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        access(c, lid, user)
        require(
            c.execute(
                "SELECT 1 FROM kb_items WHERE id=? AND library=?", (item, lid)
            ).fetchone(),
            "找不到条目",
            404,
        )
        if not c.execute(
            "DELETE FROM kb_stars WHERE username=? AND item=?", (user, item)
        ).rowcount:
            c.execute("INSERT INTO kb_stars VALUES(?,?)", (user, item))
        return dict(ok=True)


@router.get("/{lid}/read/{item}")
def read(lid: str, item: str, active: bool = False, project_id: str = "", user=User):
    with db._cursor() as c:
        b = access(c, lid, user)
        if active or project_id:
            require(spaces.scoped(c, user, [b], project_id), "当前项目未启用此知识库")
        current = require(
            c.execute(
                "SELECT * FROM kb_items WHERE library=? AND id=?", (lid, item)
            ).fetchone(),
            "条目不存在",
            404,
        )
        result = dict(current)
        if (active or project_id) and result["kind"] == "wiki":
            require(b["options"]["wiki"], "该库未启用 Wiki")
        result.update(res.metadata(c, item))
        result["original"] = bool(
            c.execute("SELECT 1 FROM kb_originals WHERE item=?", (item,)).fetchone()
        )
        result["starred"] = bool(
            c.execute(
                "SELECT 1 FROM kb_stars WHERE username=? AND item=?", (user, item)
            ).fetchone()
        )
        if (
            current["kind"] == "doc"
            and b["kind"] == "personal"
            and not (active or project_id)
        ):
            result["contributions"] = rows(
                c,
                """SELECT x.target AS library,x.copy_id AS id,i.version FROM kb_contributions x
                JOIN kb_items i ON i.id=x.copy_id AND i.library=x.target
                WHERE x.original=? AND EXISTS (
                    SELECT 1 FROM policy_books p JOIN kb_members m ON m.team=p.recipient
                    WHERE p.library=x.target AND m.username=?
                ) ORDER BY x.rowid DESC""",
                item,
                user,
            )
        result["backlinks"] = []
        if current["kind"] == "wiki":
            for p in c.execute(
                "SELECT id,body FROM kb_items WHERE library=? AND kind='wiki' AND id<>?",
                (lid, item),
            ):
                if current["title"] in re.findall(r"\[\[([^\]\n]+)\]\]", p["body"]):
                    result["backlinks"].append(p["id"])
        result["refs"] = json.loads(result["refs"])
        if current["kind"] == "wiki":
            basis = c.execute(
                "SELECT basis FROM kb_evidence WHERE item=? AND version=?",
                (item, current["version"]),
            ).fetchone()
            result["evidence"] = json.loads(basis[0]) if basis else []
            for ref in result["evidence"]:
                ref["stale"] = not bool(
                    c.execute(
                        "SELECT 1 FROM kb_items WHERE library=? AND id=? AND version=?",
                        (lid, ref["id"], ref["version"]),
                    ).fetchone()
                )
        result["history"] = rows(
            c, "SELECT * FROM kb_history WHERE item=? ORDER BY version DESC", item
        )
        for h in result["history"]:
            h["refs"] = json.loads(h["refs"])
        if (
            current["kind"] == "wiki"
            and result["history"]
            and not (active or project_id)
        ):
            evidence = dict(
                c.execute("SELECT version,basis FROM kb_evidence WHERE item=?", (item,))
            )
            for h in result["history"]:
                h["evidence"] = json.loads(evidence.get(h["version"], "[]"))
        return result


def can_upload(b):
    require(
        b["role"] == "lead"
        or (b["role"] in ("member", "contribute") and b["options"]["members_upload"]),
        "无权投稿",
    )


@router.get("/{lid}/original/{item}")
def original(lid: str, item: str, user=User):
    with db._cursor() as c:
        access(c, lid, user)
        file = require(
            c.execute(
                "SELECT content FROM kb_originals JOIN kb_items ON item=id WHERE library=? AND id=?",
                (lid, item),
            ).fetchone(),
            "未保留原文件",
            404,
        )
        return Response(
            file[0],
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment",
                "X-Content-Type-Options": "nosniff",
            },
        )


class Revision(Input):
    version: int = Field(ge=1)
    body: str = Field(min_length=1, max_length=500000)


def can_edit(b):
    require(
        b["role"] == "lead" or (b["role"] == "member" and b["options"]["members_edit"]),
        "没有文档编辑权限",
    )


@router.post("/{lid}/revise/{item}")
def revise_document(lid: str, item: str, body: Revision, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        can_edit(access(c, lid, user))
        require(
            c.execute(
                """INSERT INTO kb_history SELECT id,version,body,refs,author,updated FROM kb_items
            WHERE id=? AND library=? AND kind='doc' AND version=?""",
                (item, lid, body.version),
            ).rowcount,
            "原文版本已变化或不存在，请刷新后重试",
            409,
        )
        c.execute(
            "UPDATE kb_items SET body=?,author=?,updated=?,version=version+1 WHERE id=?",
            (body.body, user, db._now(), item),
        )
        return dict(id=item)


@router.post("/{lid}/metadata/{item}")
def update_meta(lid: str, item: str, body: res.Metadata, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        b = access(c, lid, user)
        require(
            c.execute(
                "SELECT 1 FROM kb_items WHERE id=? AND library=? AND kind='doc'",
                (item, lid),
            ).fetchone(),
            "文档不存在",
            404,
        )
        can_edit(b)
        data = res.metadata(c, item)
        data.update(body.model_dump())
        res.write_metadata(c, item, data)
        return dict(ok=True)


@router.post("/{lid}/documents")
def upload(lid: str, body: Document, user=User):
    with db._cursor() as c:
        b = access(c, lid, user)
        can_upload(b)
        require(
            body.faq == (b["options"]["category"] == "faq"),
            "资料与知识库类型不匹配",
            422,
        )
        text, data, details = res.material(c, user, body)
        require(
            text and len(text) <= 500000 and chr(0) not in text,
            "需要 1 至 50 万字的可读文本，扫描件请先做 OCR",
            422,
        )
        c.execute("BEGIN IMMEDIATE")
        b = access(c, lid, user)
        can_upload(b)
        key = pk._new_id("doc")
        require(
            c.execute(
                "INSERT OR IGNORE INTO kb_items VALUES(?,?,'doc',?,?,'[]',1,?,?)",
                (key, lid, body.title, text, user, db._now()),
            ).rowcount,
            "已有同名文档或问题",
            409,
        )
        res.write_metadata(c, key, details)
        if data and b["options"]["keep"]:
            c.execute("INSERT INTO kb_originals VALUES(?,?)", (key, data))
        return dict(id=key)


@router.get("/{lid}/graph")
def graph(lid: str, user=User):
    with db._cursor() as c:
        b = access(c, lid, user)
        require(b["options"]["wiki"], "未启用 Wiki", 409)
        items = rows(
            c,
            "SELECT id,title,kind,refs,CASE WHEN kind='wiki' THEN body ELSE '' END body FROM kb_items WHERE library=?",
            lid,
        )
        titles = {r["title"]: r["id"] for r in items if r["kind"] == "wiki"}
        edges = []
        for r in items:
            targets = set(json.loads(r.pop("refs")))
            targets.update(
                titles[t]
                for t in re.findall(r"\[\[([^\]\n]+)\]\]", r.pop("body"))
                if t in titles
            )
            edges.extend(
                dict(source=r["id"], target=k) for k in targets if k != r["id"]
            )
        return dict(nodes=items, links=edges)


def provider():
    try:
        client = llm.get_llm()
        return client.name if client else ""
    except llm.LLMError:
        return ""


@router.post("/{lid}/policy")
def policy(lid: str, body: Policy, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        access(c, lid, user, ["lead"])
        c.execute("UPDATE kb_libraries SET prompt=? WHERE id=?", (body.prompt, lid))
        return dict(ok=True)
