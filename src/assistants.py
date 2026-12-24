"""Space references, managed wiki policies and personal Harness selections."""

import json
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

import db
import space_ipd
import resource_identity
import resource_policy as policy
import space_model
from library import Input, User, require, rows, shared, lead, visible
from library_resources import DEFAULT_PROMPT
from team_skills import member

router = APIRouter(prefix="/desk/assistants")
WIKI = "只根据提供的资料整理知识，保留来源与例外。无法核实时标明待确认，不补造事实。"
BUILTINS = [
    dict(
        id="wiki",
        kind="agent",
        name="Wiki 知识维护助手",
        description="按知识库维护设置整理资料、核对来源并生成 Wiki。",
        runtime="wiki",
        instructions=WIKI,
    ),
    dict(
        id="policy",
        kind="prompt",
        name="Wiki 组织规范",
        description="按业务主题组织规则，保留例外和冲突。",
        runtime="template",
        instructions=DEFAULT_PROMPT,
    ),
    dict(
        id="evidence",
        kind="skill",
        name="evidence-review",
        description="复核知识结论与证据的一致性。",
        runtime="template",
        instructions="## 核对步骤\n1. 逐条列出待核实的结论。\n2. 仅在已授权知识范围内查找对应来源及版本。\n3. 对照原文，区分一致、冲突和证据不足。\n## 验证\n为每条结论列出来源链接，不编造引用。",
    ),
    dict(
        id="tools",
        kind="mcp",
        name="企业知识与资源检索",
        description="Harness 与 MCP 客户端已有的只读检索工具。",
        runtime="tool",
        instructions="knowledge_search / library_search · 按当前范围检索知识\nresource_search · 发现可见资源\nresource_recommend · 按任务和项目推荐\nresource_detail · 核对资源权限与版本",
    ),
]


def migrate(c):
    had_pins = c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='assistant_pins'"
    ).fetchone()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS space_cap_refs(team TEXT,resource TEXT,version INTEGER,actor TEXT,PRIMARY KEY(team,resource));
    CREATE TABLE IF NOT EXISTS space_assistants(team TEXT,phase TEXT,resource TEXT,version INTEGER,PRIMARY KEY(team,phase));
    CREATE TABLE IF NOT EXISTS space_wiki_profile(team TEXT PRIMARY KEY,resource TEXT,version INTEGER,extra TEXT,revision INTEGER);
    CREATE TABLE IF NOT EXISTS desk_assistant_defaults(context TEXT PRIMARY KEY,resource TEXT,version INTEGER);
    CREATE TABLE IF NOT EXISTS assistant_pins(agent TEXT,version INTEGER,resource TEXT,pinned INTEGER,PRIMARY KEY(agent,version,resource));
    CREATE TABLE IF NOT EXISTS assistant_events(team TEXT,actor TEXT,action TEXT,created TEXT);
    CREATE TRIGGER IF NOT EXISTS forget_context_assistant AFTER DELETE ON kb_contexts BEGIN
        DELETE FROM desk_assistant_defaults WHERE context=OLD.id;
    END;
    """)
    # Never reconstruct lost pins from a newer publication on restart.
    if had_pins:
        return
    c.execute("""INSERT OR IGNORE INTO assistant_pins
      SELECT s.id,v.version,d.id,CASE WHEN d.team=s.team THEN d.current ELSE d.listed END
      FROM desk_skills s JOIN desk_skill_versions v ON v.skill=s.id
      JOIN json_each(CASE WHEN s.resource_kind='agent' THEN v.content ELSE '{}' END,'$.references') j
      JOIN desk_skills d ON d.id=j.value WHERE s.resource_kind='agent'""")


def pin(c, agent, version, content, team):
    for key in json.loads(content)["references"]:
        if c.execute("SELECT 1 FROM desk_skills WHERE id=?", (key,)).fetchone():
            r = require(
                c.execute(
                    """SELECT version FROM policy_releases WHERE id=?
                AND version=CASE WHEN team=? THEN current ELSE listed END""",
                    (key, team),
                ).fetchone(),
                "跨空间依赖需先通过企业发布审核",
                409,
            )
            c.execute(
                "INSERT INTO assistant_pins VALUES(?,?,?,?)",
                (agent, version, key, r[0]),
            )


def assets(c, team):
    return rows(
        c,
        """SELECT id,name,kind,owner,version,external,
        CASE WHEN kind='agent' THEN coalesce(json_extract(content,'$.runtime'),'harness') ELSE '' END runtime
        FROM policy_space_assets WHERE recipient=? ORDER BY name""",
        team,
    )


def wiki_policy(c, team):
    r = c.execute("SELECT * FROM space_wiki_profile WHERE team=?", (team,)).fetchone()
    if not r:
        return dict(
            resource="wiki",
            version=1,
            extra="",
            revision=0,
            name=BUILTINS[0]["name"],
            instructions=WIKI,
        )
    if r["resource"] == "wiki":
        return dict(r, name=BUILTINS[0]["name"], instructions=WIKI)
    option = next(
        (
            a
            for a in assets(c, team)
            if a["runtime"] == "wiki"
            and a["id"] == r["resource"]
            and a["version"] == r["version"]
        ),
        None,
    )
    if not option:
        return dict(
            r,
            name="原版本不可用，已回退到平台内置",
            instructions=WIKI,
            unavailable=True,
        )
    data = json.loads(
        c.execute(
            "SELECT content FROM desk_skill_versions WHERE skill=? AND version=?",
            (r["resource"], r["version"]),
        ).fetchone()[0]
    )
    return dict(
        r, name=option["name"], instructions=data["role"] + "\n" + data["instructions"]
    )


def audit(c, team, user, text):
    c.execute(
        "INSERT INTO assistant_events VALUES(?,?,?,?)", (team, user, text, db._now())
    )


@router.get("/builtins")
def builtins(user=User):
    return [dict(r, version=1, **resource_identity.builtin(r)) for r in BUILTINS]


@router.get("/space/{team}")
def settings(team: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        shared(c, team)
        role = require(member(c, team, user))
        options = assets(c, team)
        result = dict(
            options=options,
            advice=rows(
                c,
                """SELECT team,phase,resource,version,'' project_id,'' project_name
                FROM space_assistants a WHERE team=? AND (phase='' OR NOT EXISTS (SELECT 1 FROM managed_projects p WHERE p.team=a.team))
                UNION ALL SELECT p.team,a.phase,a.resource,a.version,p.id,p.name FROM managed_assistants a
                JOIN managed_projects p ON p.id=a.project_id WHERE p.team=? AND (p.enabled OR ?='lead')""",
                team,
                team,
                role,
            ),
        )
        if role == "lead":
            result.update(
                wiki=wiki_policy(c, team),
                events=rows(
                    c,
                    "SELECT * FROM assistant_events WHERE team=? ORDER BY rowid DESC LIMIT 15",
                    team,
                ),
                stale=rows(
                    c,
                    """SELECT r.resource,r.version FROM space_cap_refs r
                WHERE r.team=? AND NOT EXISTS(SELECT 1 FROM policy_space_assets a
                WHERE a.recipient=r.team AND a.id=r.resource AND a.version=r.version AND a.external=1)""",
                    team,
                ),
            )
        return result


class Config(Input):
    action: Literal["reference", "remove", "recommend", "wiki"]
    resource: str = ""
    version: int = 0
    phase: str = ""
    project_id: str = ""
    extra: str = Field(default="", max_length=2000)
    revision: int = 0


@router.post("/space/{team}")
def configure(team: str, body: Config, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        shared(c, team)
        lead(c, team, user)
        key, v = body.resource, body.version
        if body.action == "reference":
            r = require(
                c.execute(
                    """SELECT name FROM policy_releases WHERE id=? AND team<>? AND version=? AND version=listed""",
                    (key, team, v),
                ).fetchone(),
                "市场版本已变化或不可引用",
                409,
            )
            c.execute(
                "INSERT OR REPLACE INTO space_cap_refs VALUES(?,?,?,?)",
                (team, key, v, user),
            )
            message = f"引用 {r[0]} v{v}"
        elif body.action == "remove":
            require(
                c.execute(
                    "DELETE FROM space_cap_refs WHERE team=? AND resource=? AND version=?",
                    (team, key, v),
                ).rowcount,
                "引用已变化",
                409,
            )
            c.execute(
                "DELETE FROM space_assistants WHERE team=? AND resource=?", (team, key)
            )
            c.execute(
                "DELETE FROM managed_picks WHERE project_id IN (SELECT id FROM managed_projects WHERE team=?) AND resource=?",
                (team, key),
            )
            c.execute(
                "DELETE FROM managed_assistants WHERE project_id IN (SELECT id FROM managed_projects WHERE team=?) AND resource=?",
                (team, key),
            )
            message = f"取消引用 {key} v{v}"
        elif body.action == "recommend":
            require(body.phase in ("", *space_ipd.PHASES), "无效阶段", 422)
            project = (
                space_ipd.profile(c, team, body.project_id) if body.phase else None
            )
            if project:
                require(project["status"] != "已归档", "请先重新开启项目", 409)
                target = project["id"]
                c.execute(
                    "DELETE FROM managed_assistants WHERE project_id=? AND phase=?",
                    (target, body.phase),
                )
            else:
                require(not body.project_id, "空间默认助手不指定项目", 422)
                target = team
                c.execute(
                    "DELETE FROM space_assistants WHERE team=? AND phase=?",
                    (team, body.phase),
                )
            name = "取消"
            if key:
                r = require(
                    next(
                        (
                            a
                            for a in assets(c, team)
                            if a["id"] == key
                            and a["version"] == v
                            and a["runtime"] == "harness"
                        ),
                        None,
                    ),
                    "请选择可用的本地助手版本",
                    409,
                )
                c.execute(
                    "INSERT INTO managed_assistants VALUES(?,?,?,?)"
                    if project
                    else "INSERT INTO space_assistants VALUES(?,?,?,?)",
                    (target, body.phase, key, v),
                )
                name = r["name"] + f" v{v}"
            message = (
                (target + " " + body.phase if body.phase else "空间")
                + "推荐助手 · "
                + name
            )
        else:
            require(
                wiki_policy(c, team)["revision"] == body.revision,
                "维护配置已变更，请刷新",
                409,
            )
            require(
                (key == "wiki" and v == 1)
                or any(
                    a["runtime"] == "wiki" and a["id"] == key and a["version"] == v
                    for a in assets(c, team)
                ),
                "请选择已审核的 Wiki 助手",
                409,
            )
            c.execute(
                "INSERT OR REPLACE INTO space_wiki_profile VALUES(?,?,?,?,?)",
                (team, key, v, body.extra, body.revision + 1),
            )
            message = f"配置 Wiki 助手 · {wiki_policy(c, team)['name']} v{v}"
        if body.action in ("wiki", "remove", "reference"):
            import library_maintenance as jobs

            for row in rows(
                c,
                """SELECT l.id,json_extract(o.settings,'$.automation') mode FROM kb_libraries l
              JOIN kb_options o ON o.library=l.id JOIN space_wiki_profile w ON w.team=l.team
              WHERE l.team=? AND (?='wiki' OR w.resource=?)""",
                team,
                body.action,
                key,
            ):
                c.execute("DELETE FROM kb_drafts WHERE library=?", (row["id"],))
                c.execute(
                    "DELETE FROM kb_jobs WHERE library=? AND kind='wiki'", (row["id"],)
                )
                if row["mode"] in ("auto", "review"):
                    jobs.enqueue(c, row["id"], "wiki")
        audit(c, team, user, message)
        return dict(ok=True)


def dependencies(c, user, agent, version, config, books=None, overrides=None):
    if books is None:
        books = {
            b["id"]: dict(b, selected=False)
            for b in visible(c, user)
            if b["kind"] == "shared"
        }
    result = []
    releases = policy.pinned_releases(c, user, agent, version)
    for key in config["references"]:
        book = books.get(key)
        if book:
            result.append(
                dict(
                    id=key,
                    name=book["name"],
                    kind="knowledge",
                    status="ready" if book["selected"] else "scope",
                )
            )
            continue
        r = releases.get(key)
        if (
            r
            and overrides is not None
            and overrides.get(key, r["version"]) != r["version"]
        ):
            result.append(dict(id=key, status="conflict", unavailable=True))
            continue
        if not r:
            result.append(dict(id=key, status="unavailable", unavailable=True))
            continue
        info = {
            k: r[k] for k in ("id", "name", "owner", "kind", "version", "description")
        }
        status = "ready"
        if r["kind"] == "mcp":
            status = "manual"
        elif r["kind"] == "skill" and not policy.fits(r):
            status = "oversize"
        result.append(dict(info, status=status))
    return result


def choices(c, user, project):
    ipd = space_ipd.linked(c, user, project) if project else None
    books = visible(c, user)
    selected = (
        {b["id"] for b in space_model.scoped(c, user, books, project)}
        if project
        else set()
    )
    known = {
        b["id"]: dict(b, selected=b["id"] in selected)
        for b in books
        if b["kind"] == "shared"
    }
    recommended = []
    if ipd:
        available = {
            (a["id"], a["version"])
            for a in assets(c, ipd["team"])
            if a["runtime"] == "harness"
        }
        recommended = [
            r
            for r in rows(
                c,
                """SELECT a.resource id,a.version,a.phase,s.name,t.name owner,s.team
           FROM (SELECT resource,version,phase FROM space_assistants WHERE team=? AND phase=''
                 UNION ALL SELECT resource,version,phase FROM managed_assistants WHERE project_id=? AND phase=?) a JOIN desk_skills s ON s.id=a.resource JOIN kb_teams t ON t.id=s.team
           ORDER BY a.phase DESC""",
                ipd["team"],
                ipd["project_id"],
                ipd["phase"],
            )
            if (r["id"], r["version"]) in available
        ]
        for item in recommended:
            item["external"] = item["team"] != ipd["team"]
    agents = []
    overrides = policy.overrides(c, project)
    for r in policy.enabled(c, user, project, kind="agent", full=True):
        r.pop("files")
        cfg = json.loads(r.pop("content"))
        if cfg.get("runtime", "harness") != "harness":
            continue
        deps = dependencies(c, user, r["id"], r["version"], cfg, known, overrides)
        match = next(
            (
                a
                for a in recommended
                if a["id"] == r["id"] and a["version"] == r["version"]
            ),
            None,
        )
        agents.append(
            dict(
                r,
                role=cfg["role"],
                instructions=cfg["instructions"],
                dependencies=deps,
                recommended=(match["phase"] or "空间") if match else "",
                valid=not any(d.get("unavailable") for d in deps),
            )
        )
    agents.sort(key=lambda a: not a["recommended"])
    return agents, recommended


class Selection(Input):
    project: str = ""
    agent: str | None = None
    version: int = 0
    component: str = ""


@router.post("/default")
def default(body: Selection, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(body.project, "请先关联工作环境", 422)
        space_model.environment(c, user, body.project)
        c.execute(
            "DELETE FROM desk_assistant_defaults WHERE context=?", (body.project,)
        )
        if body.agent:
            agents, _ = choices(c, user, body.project)
            require(
                any(
                    a["id"] == body.agent
                    and a["version"] == body.version
                    and a["valid"]
                    for a in agents
                ),
                "助手未启用或依赖不可用",
                409,
            )
            c.execute(
                "INSERT INTO desk_assistant_defaults VALUES(?,?,?)",
                (body.project, body.agent, body.version),
            )
        return dict(ok=True)


@router.post("/runtime")
def runtime(body: Selection, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        if body.project:
            space_model.environment(c, user, body.project)
        agents, recommended = choices(c, user, body.project)
        default = c.execute(
            "SELECT resource,version FROM desk_assistant_defaults WHERE context=?",
            (body.project,),
        ).fetchone()
        key, version = (
            (body.agent, body.version)
            if body.agent is not None
            else tuple(default or ("", 0))
        )
        active = next(
            (
                a
                for a in agents
                if a["id"] == key and a["version"] == version and a["valid"]
            ),
            None,
        )
        if body.component:
            require(active, "助手已失效", 403)
            d = require(
                next(
                    (
                        r
                        for r in active["dependencies"]
                        if r["id"] == body.component
                        and r["kind"] in ("skill", "prompt")
                        and r["status"] == "ready"
                    ),
                    None,
                )
            )
            v = require(policy.release(c, user, d["id"], d["version"]), "依赖已失效", 403)
            return dict(
                d,
                content=json.loads(v["content"])["template"]
                if d["kind"] == "prompt"
                else v["content"],
                files=json.loads(v["files"] or "{}"),
            )
        return dict(
            agents=[
                {k: v for k, v in a.items() if k != "instructions"} for a in agents
            ],
            active=active,
            default=default[0] if default else "",
            recommended=recommended,
            unavailable=bool(key and not active),
        )
