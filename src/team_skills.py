"""Govern skills and declarative capabilities. No execution, project traces or knowledge dependencies."""

import re
import json
from typing import Literal

import yaml
from fastapi import APIRouter
from pydantic import Field

import capabilities
import db
import resource_identity
import resource_policy as policy
import market_review as market_flow
from library import Input, User, require, rows, shared
from project_knowledge import _new_id

router = APIRouter(prefix="/desk/skills")


# Revision state is independent of the published and market version pointers.
TRANSITIONS = {
    "draft": {"submit": "pending", "discard": "idle"},
    "pending": {"withdraw": "draft", "reject": "rejected", "publish": "idle"},
    "rejected": {"submit": "pending", "discard": "idle"},
    "idle": {"restore": "idle"},
}


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS desk_skills(
      id TEXT PRIMARY KEY, team TEXT NOT NULL, name TEXT NOT NULL,
      revision INTEGER DEFAULT 1, current INTEGER DEFAULT 0, listed INTEGER DEFAULT 0,
      state TEXT NOT NULL, draft TEXT, description TEXT, author TEXT,
      comment TEXT DEFAULT '', updated TEXT NOT NULL, UNIQUE(team,name));
    CREATE TABLE IF NOT EXISTS desk_skill_versions(
      skill TEXT, version INTEGER, content TEXT, description TEXT, author TEXT,
      publisher TEXT, note TEXT, created TEXT, PRIMARY KEY(skill,version));
    CREATE TABLE IF NOT EXISTS desk_skill_choices(
      username TEXT, skill TEXT, version INTEGER, PRIMARY KEY(username,skill));
    CREATE TABLE IF NOT EXISTS desk_skill_events(
      skill TEXT, action TEXT, actor TEXT, version INTEGER, note TEXT, created TEXT);
    CREATE INDEX IF NOT EXISTS desk_skill_events_by_skill ON desk_skill_events(skill);
    CREATE TABLE IF NOT EXISTS desk_skill_updates(
      username TEXT, skill TEXT, previous INTEGER, project TEXT, PRIMARY KEY(username,skill));
    """)
    for table, fields in {
        "desk_skill_choices": ["project"],
        "desk_skills": ["maintainer", "summary", "files", "resource_kind"],
        "desk_skill_versions": ["files"],
    }.items():
        existing = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for field in fields:
            if field not in existing:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {field} TEXT DEFAULT ''")
    c.execute("UPDATE desk_skills SET resource_kind='skill' WHERE resource_kind=''")
    c.execute("UPDATE desk_skills SET maintainer=author WHERE maintainer='' ")


def attachments(files):
    require(
        len(files) <= 24 and sum(map(len, files.values())) <= 80000,
        "附件最多 24 份、共 8 万字符",
        422,
    )
    seen = set()
    for path, text in files.items():
        require(
            len(path) <= 160
            and re.fullmatch(
                r"(references|assets|templates)/(?:[\w-]+/)*[\w-][\w .-]*\.(md|txt)",
                path,
            )
            and path.casefold() not in seen
            and "\x00" not in text,
            "仅接受 references、assets 或 templates 下不重名的 Markdown 与文本文件",
            422,
        )
        seen.add(path.casefold())
    return json.dumps(files, ensure_ascii=False)


class Draft(Input):
    template_release: str = Field(default="", max_length=100)
    kind: Literal["skill", "prompt", "agent", "mcp"] = "skill"
    content: str = Field(min_length=1, max_length=100000)
    revision: int = Field(default=0, ge=0)
    submit: bool = False
    summary: str = Field(default="", max_length=400)
    files: dict[str, str] = Field(default_factory=dict)


class Action(Input):
    proposals: dict[str, int] = Field(default_factory=dict)
    action: Literal[
        "scope",
        "discard",
        "assign",
        "dismiss",
        "submit",
        "withdraw",
        "reject",
        "publish",
        "retire",
        "restore",
        "list",
        "unlist",
        "enable",
        "disable",
    ]
    revision: int
    expected_pins: dict[str, int] = Field(default_factory=dict)
    project: str = ""
    maintainer: str = ""
    release: str = Field(default="", max_length=400)
    version: int = 0
    note: str = Field(default="", max_length=400)


def parse(text):
    match = re.fullmatch(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n(.+)", text, re.S)
    require(match and match[2].strip(), "请保留 YAML 头部并填写 Markdown 正文", 422)
    require(len(match[1]) <= 4096 and "\x00" not in text, "头部过长或含无效字符", 422)
    try:
        require(
            not any(
                isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken))
                for t in yaml.scan(match[1])
            ),
            "请移除 YAML 锚点和别名",
            422,
        )
        data = yaml.safe_load(match[1])
    except (yaml.YAMLError, RecursionError):
        require(False, "无法解析 YAML 头部", 422)
    require(isinstance(data, dict), "请填写 name 与 description", 422)
    name = data.get("name")
    desc = data.get("description")
    require(
        isinstance(name, str)
        and len(name) <= 64
        and re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", name),
        "name 使用小写英文、数字及单个连字符，最多 64 字符",
        422,
    )
    require(
        isinstance(desc, str) and 0 < len(desc.strip()) <= 1024,
        "description 需要 1 至 1024 个字符",
        422,
    )
    return name, desc.strip()


def member(c, team, user):
    row = c.execute(
        "SELECT role FROM kb_members WHERE team=? AND username=?", (team, user)
    ).fetchone()
    return row[0] if row else None


def lookup(c, sid):
    return require(
        c.execute("SELECT * FROM desk_skills WHERE id=?", (sid,)).fetchone(),
        "未找到能力",
        404,
    )


def event(c, sid, action, user, version=0, note=""):
    c.execute(
        "INSERT INTO desk_skill_events VALUES(?,?,?,?,?,?)",
        (sid, action, user, version, note, db._now()),
    )

    import skill_improvements

    skill_improvements.changed(c, sid, action, user, version, note)


def prune(c, team):
    policy.prune(c, team)
    c.execute(
        """INSERT OR REPLACE INTO desk_skill_updates
        SELECT x.username,x.skill,x.version,x.project FROM desk_skill_choices x
        JOIN desk_skills s ON s.id=x.skill WHERE s.team=? AND s.listed>0 AND s.listed<>x.version
        AND NOT EXISTS(SELECT 1 FROM kb_members m WHERE m.team=s.team AND m.username=x.username)""",
        (team,),
    )
    c.execute(
        "DELETE FROM desk_skill_updates WHERE skill IN (SELECT id FROM desk_skills WHERE team=? AND listed=0)",
        (team,),
    )
    c.execute(
        """UPDATE desk_skills SET maintainer=(SELECT username FROM kb_members WHERE team=? AND role='lead' LIMIT 1)
        WHERE team=? AND NOT EXISTS(SELECT 1 FROM kb_members m WHERE m.team=? AND m.username=desk_skills.maintainer AND m.role IN ('member','lead'))""",
        (team, team, team),
    )
    # An external reader may retain only the exact version listed for the enterprise.
    c.execute(
        """DELETE FROM desk_skill_choices AS x WHERE EXISTS (
        SELECT 1 FROM desk_skills s WHERE s.id=x.skill AND s.team=? AND
        (s.current=0 OR (s.listed<>x.version AND NOT EXISTS(
         SELECT 1 FROM kb_members m WHERE m.team=s.team AND m.username=x.username))))""",
        (team,),
    )


@router.post("/create/{team}")
def create(team: str, body: Draft, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        shared(c, team)
        require(member(c, team, user) in ("member", "lead"))
        name, description = (
            parse(body.content)
            if body.kind == "skill"
            else capabilities.validate(c, user, body.kind, body.content, body.files)
        )
        sid = _new_id(body.kind)
        require(
            c.execute(
                """INSERT OR IGNORE INTO desk_skills(id,team,name,state,draft,description,author,updated)
          VALUES(?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    team,
                    name,
                    "pending" if body.submit else "draft",
                    body.content,
                    description,
                    user,
                    db._now(),
                ),
            ).rowcount,
            "空间内已有同名能力",
            409,
        )
        c.execute(
            "UPDATE desk_skills SET resource_kind=?,maintainer=?,summary=?,files=? WHERE id=?",
            (body.kind, user, body.summary, attachments(body.files), sid),
        )
        event(c, sid, "submit" if body.submit else "create", user)
        rid = resource_identity.lookup(c, "team", sid)
        if body.template_release:
            from assistants import BUILTINS

            require(
                any(
                    b["kind"] == body.kind
                    and b["runtime"] != "tool"
                    and resource_identity.builtin(b)["release_id"]
                    == body.template_release
                    for b in BUILTINS
                ),
                "派生模板的类型或版本不匹配",
                422,
            )
            c.execute(
                "INSERT INTO resource_template_origins VALUES(?,?)",
                (rid, body.template_release),
            )
        return dict(id=sid, resource_id=rid)


def editable(s, role, user):
    return role == "lead" or (
        role == "member"
        and (
            (s["state"] == "idle" and s["current"])
            or (s["state"] != "idle" and s["author"] == user)
        )
    )


@router.post("/{sid}/draft")
def edit(sid: str, body: Draft, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        s = lookup(c, sid)
        require(body.kind == s["resource_kind"], "修订不可更改资源类型", 422)
        require(editable(s, member(c, s["team"], user), user))
        require(
            s["revision"] == body.revision and s["state"] != "pending",
            "版本或审核状态已变化，请刷新",
            409,
        )
        name, description = (
            parse(body.content)
            if body.kind == "skill"
            else capabilities.validate(c, user, body.kind, body.content, body.files)
        )
        if body.kind == "agent":
            previous = (
                s["draft"]
                or c.execute(
                    "SELECT content FROM desk_skill_versions WHERE skill=? ORDER BY version DESC LIMIT 1",
                    (sid,),
                ).fetchone()[0]
            )
            require(
                json.loads(previous).get("runtime", "harness")
                == json.loads(body.content).get("runtime", "harness"),
                "修订不可切换助手运行环境",
                422,
            )
        require(name == s["name"], "修订时请保持 name 不变", 422)
        c.execute(
            """UPDATE desk_skills SET state=?,draft=?,description=?,author=?,comment='',
          updated=?,revision=revision+1 WHERE id=?""",
            (
                "pending" if body.submit else "draft",
                body.content,
                description,
                user,
                db._now(),
                sid,
            ),
        )
        c.execute(
            "UPDATE desk_skills SET summary=?,files=? WHERE id=?",
            (body.summary, attachments(body.files), sid),
        )
        event(c, sid, "submit" if body.submit else "edit", user)
        return dict(id=sid)


def validate_enable(c, user, sid, version, *, offer=True, environment=""):
    selected = require(
        policy.release(c, user, sid, version, offer=offer), "请选择当前可用版本"
    )
    if selected["kind"] == "agent":
        import assistants

        cfg = json.loads(selected["content"])
        require(cfg.get("runtime") != "wiki", "请由负责人在空间绑定 Wiki 助手", 409)
        capabilities.validate(c, user, "agent", selected["content"], {})
        deps = assistants.dependencies(
            c, user, sid, version, cfg, overrides=policy.overrides(c, environment)
        )
        require(
            not any(d.get("unavailable") for d in deps),
            "助手依赖的固定版本不可用或与环境设置冲突",
            409,
        )
    require(
        selected["kind"] != "skill" or policy.fits(selected),
        "超出加载上限，请导出或精简后重新发布",
        422,
    )


@router.post("/{sid}/action")
def act(sid: str, body: Action, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        s = lookup(c, sid)
        op = body.action
        role = member(c, s["team"], user)
        if op == "disable":
            pins = dict(
                c.execute(
                    """SELECT x.context,x.version FROM environment_choices x
                JOIN kb_contexts e ON e.id=x.context
                WHERE e.username=? AND x.skill=? AND x.version>0""",
                    (user, sid),
                )
            )
            require(
                pins == body.expected_pins,
                "环境固定版本已变化，请刷新后确认全部停用",
                409,
            )
            c.execute(
                """DELETE FROM environment_choices WHERE skill=? AND version>0
                AND context IN (SELECT id FROM kb_contexts WHERE username=?)""",
                (sid, user),
            )
            c.execute(
                """DELETE FROM desk_assistant_defaults WHERE resource=? AND
                context IN (SELECT id FROM kb_contexts WHERE username=?)""",
                (sid, user),
            )
            c.execute(
                "DELETE FROM desk_skill_choices WHERE username=? AND skill=?",
                (user, sid),
            )
            return dict(ok=True)
        require(role or s["listed"])
        require(s["revision"] == body.revision, "状态已变化，请刷新后重试", 409)
        current, listed, state = s["current"], s["listed"], s["state"]
        transitions = TRANSITIONS.get(state, {})
        if op == "assign":
            require(
                role == "lead"
                and member(c, s["team"], body.maintainer) in ("lead", "member")
            )
            c.execute(
                "UPDATE desk_skills SET maintainer=?,revision=revision+1 WHERE id=?",
                (body.maintainer, sid),
            )
            event(c, sid, op, user, current, body.maintainer)
            return dict(ok=True)
        if op == "discard":
            require(
                editable(s, role, user) and current and op in transitions,
                "只能放弃未送审的修订",
                409,
            )
            c.execute(
                "UPDATE desk_skills SET draft=NULL,description=NULL,comment='',files='',summary='',state='idle',revision=revision+1 WHERE id=?",
                (sid,),
            )
            event(c, sid, op, user, current)
            return dict(ok=True)
        if op in ("scope", "enable", "list"):
            require(not market_flow.blocked(c, "skill", sid), "管理员已禁用此能力", 409)
        if op in ("scope", "enable", "dismiss"):
            if body.project:
                require(
                    c.execute(
                        "SELECT 1 FROM kb_contexts WHERE username=? AND id=?",
                        (user, body.project),
                    ).fetchone(),
                    "项目已不可用",
                )
            if op == "scope":
                require(
                    c.execute(
                        "UPDATE desk_skill_choices SET project=? WHERE username=? AND skill=? AND version=?",
                        (body.project, user, sid, body.version),
                    ).rowcount,
                    "启用版本已变化，请刷新",
                    409,
                )
                return dict(ok=True)
            c.execute(
                "DELETE FROM desk_skill_updates WHERE username=? AND skill=?",
                (user, sid),
            )
            if op == "dismiss":
                return dict(ok=True)
            validate_enable(c, user, sid, body.version)
            c.execute(
                """DELETE FROM desk_assistant_defaults WHERE resource=? AND context IN
                (SELECT id FROM kb_contexts WHERE username=?) AND (version<>? OR (?<>'' AND context<>?))
                AND NOT EXISTS(SELECT 1 FROM environment_choices e WHERE e.context=desk_assistant_defaults.context
                  AND e.skill=desk_assistant_defaults.resource AND e.version=desk_assistant_defaults.version)""",
                (sid, user, body.version, body.project, body.project),
            )
            c.execute(
                "INSERT OR REPLACE INTO desk_skill_choices(username,skill,version,project) VALUES(?,?,?,?)",
                (user, sid, body.version, body.project),
            )
            return dict(ok=True)
        if op in ("submit", "withdraw"):
            require(editable(s, role, user))
            require(
                op in transitions,
                "当前状态不支持该操作",
                409,
            )
            state = transitions[op]
        else:
            require(role == "lead")
        version = current
        comment = s["comment"]
        if op in ("reject", "publish"):
            require(op in transitions, "只可审核已提交的版本", 409)
        if op == "publish" and s["resource_kind"] == "skill":
            import skill_improvements

            skill_improvements.before_publish(c, s, user, body.proposals)
        if op == "reject":
            comment = require(body.note, "请填写退回原因", 422)
            state = transitions[op]
        if op in ("publish", "restore"):
            content, description, author = s["draft"], s["description"], s["author"]
            if op == "restore":
                require(op in transitions, "请先完成当前修订", 409)
                old = require(
                    c.execute(
                        "SELECT * FROM desk_skill_versions WHERE skill=? AND version=?",
                        (sid, body.version),
                    ).fetchone(),
                    "历史版本不存在",
                    404,
                )
                content, description, author = (
                    old["content"],
                    old["description"],
                    old["author"],
                )
            if s["resource_kind"] == "agent":
                capabilities.validate(c, user, "agent", content, {})
            version = c.execute(
                "SELECT coalesce(max(version),0)+1 FROM desk_skill_versions WHERE skill=?",
                (sid,),
            ).fetchone()[0]
            note = body.release if op == "publish" else f"恢复自 v{body.version}"
            c.execute(
                "INSERT INTO desk_skill_versions VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    sid,
                    version,
                    content,
                    description,
                    author,
                    user,
                    note,
                    db._now(),
                    old["files"] if op == "restore" else s["files"],
                ),
            )
            if s["resource_kind"] == "agent":
                import assistants

                if op == "restore":
                    c.execute(
                        "INSERT INTO assistant_pins SELECT agent,?,resource,pinned FROM assistant_pins WHERE agent=? AND version=?",
                        (version, sid, body.version),
                    )
                else:
                    assistants.pin(c, sid, version, content, s["team"])
            current = version
            state = transitions[op]
            c.execute(
                "UPDATE desk_skills SET draft=NULL,description=NULL,summary='',files='' WHERE id=?",
                (sid,),
            )
        if op == "list":
            require(current and current != listed, "没有可以上架的新版本", 409)
            rid = market_flow.record(
                c, "skill", sid, s["team"], s["name"], current, listed, user
            )
            event(c, sid, "request_market", user, current)
            return dict(review=rid)
        if op == "unlist":
            require(listed, "尚未上架", 409)
            version = listed
            listed = 0
        if op in ("unlist", "retire", "publish", "restore"):
            market_flow.cancel(c, "skill", sid, user, "团队版本或分发状态已变化")
        if op in ("unlist", "retire") and s["listed"]:
            market_flow.record(
                c,
                "skill",
                sid,
                s["team"],
                s["name"],
                s["listed"],
                0,
                user,
                state="removed",
            )
        if op == "retire":
            require(current, "已经停发", 409)
            current = listed = 0
        c.execute(
            """UPDATE desk_skills SET revision=revision+1,state=?,current=?,listed=?,comment=?,updated=? WHERE id=?""",
            (
                state,
                current,
                listed,
                comment if state == "rejected" else "",
                db._now(),
                sid,
            ),
        )
        event(c, sid, op, user, version, body.note)
        prune(c, s["team"])
        return dict(id=sid)


@router.get("/references")
def reference_options(user=User):
    from library import visible

    with db._cursor() as c:
        c.execute("BEGIN")
        return [
            dict(id=b["id"], name=b["name"], owner=b["owner"], kind="knowledge")
            for b in visible(c, user)
            if b["kind"] == "shared"
        ] + [
            {key: entry[key] for key in ("id", "name", "owner", "kind")}
            for entry in directory(c, user)
            if entry["kind"] != "agent"
        ]


@router.get("/runtime")
def runtime(project: str = "", brief: bool = False, skill: str = "", user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        records = policy.enabled(
            c, user, project, kind="skill", sid=skill, full=not brief
        )
        if brief:
            return records
        for row in records:
            row["files"] = json.loads(row["files"] or "{}")
        return records


@router.get("")
def catalog(team: str = "", market: bool = False, sid: str = "", user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        return directory(c, user, team, market, sid)


def directory(c, user, team="", market=False, sid=""):
    if team:
        require(member(c, team, user))
    projects = rows(
        c, "SELECT id,name FROM kb_contexts WHERE username=? ORDER BY name", user
    )
    result = []
    pins = {}
    for pin in rows(
        c,
        """SELECT x.skill,x.version,e.id,e.name FROM environment_choices x
        JOIN kb_contexts e ON e.id=x.context WHERE e.username=? AND x.version>0 ORDER BY e.name""",
        user,
    ):
        pins.setdefault(pin.pop("skill"), []).append(pin)
    # Keep editable drafts and blocked owner records, but load version metadata
    # in the same snapshot without reading all market configurations up front.
    for row in c.execute(
        f"""SELECT s.*,i.resource_id,t.name owner,m.role,x.version enabled,
          coalesce(x.project,u.project,'') project,u.previous,r.version offered,
          EXISTS(SELECT 1 FROM market_blocks b WHERE b.kind='skill' AND b.resource=s.id) locked
      FROM desk_skills s
      JOIN resource_identities i ON i.source='team' AND i.source_id=s.id
      JOIN kb_teams t ON t.id=s.team
      LEFT JOIN kb_members m ON m.team=s.team AND m.username=:user
      LEFT JOIN policy_releases r ON r.id=s.id AND r.version={policy.OFFER_VERSION}
      LEFT JOIN desk_skill_choices x ON x.skill=s.id AND x.username=:user
      LEFT JOIN desk_skill_updates u ON u.skill=s.id AND u.username=:user
      WHERE (s.team=:team OR :team='') AND (s.id=:sid OR :sid='') AND (s.listed>0 OR m.role IS NOT NULL)
      ORDER BY s.updated DESC,s.rowid DESC""",
        dict(user=user, team=team, sid=sid, market=market),
    ).fetchall():
        s = dict(row)
        role = s["role"]
        version = s["offered"] or 0
        editing = bool(team and not market and editable(s, role, user))
        locked = bool(s["locked"])
        if locked:
            if not (team and role == "lead" and not market):
                continue
            version = s["current"]
        if not version and not editing:
            continue
        info = dict(
            **resource_identity.identity(
                s["resource_id"], "team", s["resource_kind"], version
            ),
            id=s["id"],
            kind=s["resource_kind"],
            name=s["name"],
            team=s["team"],
            owner=s["owner"],
            revision=s["revision"],
            enabled=s["enabled"],
            environment_pins=pins.get(s["id"], []),
            version=version,
            listed=s["listed"],
            editable=editing,
            blocked=locked,
            project=s["project"],
            previous=s["previous"],
            scope_name=next(
                (p["name"] for p in projects if p["id"] == s["project"]), "所有目录"
            ),
        )
        if sid:
            info["projects"] = projects
        if team and not market:
            info["maintainer"] = s["maintainer"]
            if sid and s["resource_kind"] == "skill" and not locked:
                info["datasets_enabled"] = role in ("lead", "member") and bool(s["current"])
                info["can_govern"] = role == "lead" or (
                    role == "member" and s["maintainer"] == user
                )
            if sid and info.get("can_govern") and editing:
                info["proposals"] = rows(
                    c,
                    """SELECT id,title,revision,state FROM skill_improvements
                    WHERE skill=? AND state IN ('verify','ready') ORDER BY rowid""",
                    sid,
                )
            if role == "lead":
                info["review"] = market_flow.latest(c, "skill", s["id"])
                info["signals"] = rows(
                    c,
                    "SELECT category,count(*) total FROM desk_feedback WHERE kind='skill' AND resource=? GROUP BY category",
                    s["id"],
                )
                info["distribution"] = rows(
                    c,
                    "SELECT version,count(DISTINCT username) AS total FROM policy_selections WHERE skill=? GROUP BY version ORDER BY version DESC",
                    s["id"],
                )
                if sid:
                    info["candidates"] = rows(
                        c,
                        "SELECT username FROM kb_members WHERE team=? AND role IN ('lead','member')",
                        team,
                    )
        if version:
            fields = "description,created,author,note" + (
                ",content,files"
                if sid
                else (",content" if s["resource_kind"] != "skill" else "")
            )
            info.update(
                dict(
                    c.execute(
                        f"SELECT {fields} FROM desk_skill_versions WHERE skill=? AND version=?",
                        (s["id"], version),
                    ).fetchone()
                )
            )
            if s["resource_kind"] != "skill":
                config = json.loads(info["content"])
                info.update(tags=config["tags"], phases=config["phases"])
                if s["resource_kind"] == "agent":
                    info["runtime"] = config.get("runtime", "harness")
                if not sid:
                    del info["content"]
                elif s["resource_kind"] == "agent":
                    import assistants

                    info["dependencies"] = assistants.dependencies(
                        c, user, sid, version, config
                    )
            if sid:
                info["files"] = json.loads(info["files"] or "{}")
        if editing:
            info.update(
                state=s["state"],
                draft_author=s["author"],
                draft_description=s["description"],
                updated=s["updated"],
            )
            if sid:
                if s["resource_kind"] == "agent" and s["draft"]:
                    info["draft_dependencies"] = capabilities.references(
                        c, user, json.loads(s["draft"])["references"]
                    )
                info.update(
                    draft=s["draft"],
                    comment=s["comment"],
                    summary=s["summary"],
                    draft_files=json.loads(s["files"] or "{}"),
                )
            if sid and role == "lead":
                info["events"] = rows(
                    c,
                    "SELECT * FROM desk_skill_events WHERE skill=? ORDER BY rowid DESC LIMIT 40",
                    sid,
                )
        if sid and role and not market and (s["current"] or role == "lead"):
            info["versions"] = rows(
                c,
                "SELECT * FROM desk_skill_versions WHERE skill=? ORDER BY version DESC",
                sid,
            )
            show_feedback = s["resource_kind"] == "skill" and s["current"] and not locked
            if show_feedback:
                manage = role == "lead" or (role == "member" and user == s["maintainer"])
                feedback = {}
                for number, category, total in c.execute(
                    """SELECT version, category, count(*) FROM desk_feedback
                    WHERE team=? AND kind='skill' AND resource=?
                    AND (category IN ('used','helpful') OR (? AND category IN ('error','missing','suggest')))
                    GROUP BY version, category""",
                    (s["team"], sid, manage),
                ):
                    feedback.setdefault(number, {})[category] = total
            for v in info["versions"]:
                if show_feedback:
                    v["feedback"] = feedback.get(v["version"], {})
                if (
                    s["resource_kind"] == "agent"
                    and v["version"] == s["enabled"]
                    and v["version"] != version
                ):
                    import assistants

                    v["dependencies"] = assistants.dependencies(
                        c, user, sid, v["version"], json.loads(v["content"])
                    )
                v["files"] = json.loads(v["files"] or "{}")
        result.append(info)
    if sid:
        return require(result, "能力不可用或权限已变化", 404)[0]
    return result
