"""Team projects have stable IDs. Space membership remains the access boundary."""

import json
from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, field_validator

import db
from library import Input, User, require, rows, shared, lead, visible
from repository_identity import canonical
from project_knowledge import _new_id

router = APIRouter(prefix="/desk/spaces")
PHASES = ("概念", "计划", "开发", "验证", "发布", "生命周期")


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS space_reviews(
      team TEXT, number INTEGER, revision INTEGER, author TEXT, updated TEXT, data TEXT,
      archived TEXT, snapshot TEXT, PRIMARY KEY(team,number));
    CREATE TABLE IF NOT EXISTS space_ipd(
      team TEXT PRIMARY KEY, revision INTEGER, enabled INTEGER, phase TEXT, status TEXT,
      manager TEXT, goal TEXT, stack TEXT, start TEXT, finish TEXT, repositories TEXT);
    CREATE TABLE IF NOT EXISTS space_ipd_history(
      team TEXT, revision INTEGER, actor TEXT, created TEXT, phase TEXT, status TEXT,
      note TEXT, action TEXT, PRIMARY KEY(team,revision));
    CREATE TABLE IF NOT EXISTS space_phase_picks(
      team TEXT,phase TEXT,resource TEXT,PRIMARY KEY(team,phase,resource));
    CREATE TABLE IF NOT EXISTS space_context_link(
      context TEXT PRIMARY KEY, team TEXT);
    """)


class Profile(Input):
    name: str = Field(default="", max_length=100)
    revision: int = Field(default=0, ge=0)
    enabled: bool = True
    phase: str
    status: Literal["筹备", "进行中", "暂停", "已完成"]
    manager: str
    goal: str = Field(default="", max_length=400)
    stack: str = Field(default="", max_length=160)
    start: date | None = None
    finish: date | None = None
    repositories: list[str] = Field(default_factory=list, max_length=30)
    note: str = Field(default="", max_length=400)

    @field_validator("repositories")
    @classmethod
    def normalize(cls, values):
        return list(dict.fromkeys(canonical(v) for v in values if v.strip()))


def profile(c, team, project_id=""):
    if project_id:
        row = require(
            c.execute(
                "SELECT * FROM managed_projects WHERE team=? AND id=?",
                (team, project_id),
            ).fetchone(),
            "项目不存在或不属于此空间",
            404,
        )
    else:
        matches = c.execute(
            "SELECT * FROM managed_projects WHERE team=? LIMIT 2", (team,)
        ).fetchall()
        require(len(matches) < 2, "空间有多个项目，请指定项目", 409)
        row = matches[0] if matches else None
    if row:
        return dict(
            row,
            project_id=row["id"],
            space_id=team,
            repositories=json.loads(row["repositories"]),
            enabled=bool(row["enabled"]),
        )


def linked(c, user, cid):
    row = c.execute(
        """SELECT p.team,p.team space_id,p.id project_id,p.name,p.phase,p.status,p.stack
        FROM managed_links x JOIN kb_contexts a ON a.id=x.context
        JOIN managed_projects p ON p.id=x.project_id AND p.enabled=1 AND p.status<>'已归档'
        JOIN kb_members m ON m.team=p.team AND m.username=a.username
        WHERE x.context=? AND a.username=?""",
        (cid, user),
    ).fetchone()
    return dict(row) if row else None


def prune(c):
    c.execute("""DELETE FROM managed_links AS x WHERE NOT EXISTS(
        SELECT 1 FROM kb_contexts a JOIN managed_projects p ON p.id=x.project_id
        JOIN kb_members m ON m.username=a.username AND m.team=p.team WHERE a.id=x.context)""")
    for p in rows(
        c,
        """SELECT p.*,s.owner FROM managed_projects p JOIN kb_spaces s ON s.id=p.team
        WHERE p.status<>'已归档' AND NOT EXISTS(SELECT 1 FROM kb_members m WHERE m.team=p.team AND m.username=p.manager
        AND m.role IN ('member','lead'))""",
    ):
        c.execute(
            "UPDATE managed_projects SET manager=?,revision=revision+1 WHERE id=?",
            (p["owner"], p["id"]),
        )
        c.execute(
            "INSERT INTO managed_history VALUES(?,?,?,?,?,?,?,?)",
            (
                p["id"],
                p["revision"] + 1,
                "系统",
                db._now(),
                p["phase"],
                p["status"],
                "原负责人权限变化，已移交给 " + p["owner"],
                "负责人变更",
            ),
        )


def phase_options(c, team, phase, pid):
    return rows(
        c,
        """
        SELECT resources.*,x.resource IS NOT NULL AS picked FROM (
          SELECT l.id,l.name,'knowledge' kind,0 version,0 matched,
            t.name source_name,l.team<>? AS external
          FROM kb_libraries l JOIN kb_teams t ON t.id=l.team
          WHERE EXISTS(SELECT 1 FROM policy_books b WHERE b.library=l.id AND b.recipient=?)
          UNION ALL
          SELECT v.id,v.name,v.kind,v.version,
            CASE WHEN v.kind='skill' THEN 0 ELSE EXISTS(
              SELECT 1 FROM json_each(v.content,'$.phases') WHERE value=?) END,
            v.owner,v.external
          FROM policy_space_assets v WHERE v.recipient=?
        ) resources LEFT JOIN managed_picks x ON x.resource=resources.id AND x.project_id=? AND x.phase=?
        ORDER BY picked DESC,resources.name""",
        team,
        team,
        phase,
        team,
        pid,
        phase,
    )


class Picks(Input):
    revision: int
    resources: list[str] = Field(max_length=100)


@router.post("/{team}/ipd/picks")
def pick(team: str, body: Picks, project_id: str = "", user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        lead(c, team, user)
        p = profile(c, team, project_id)
        require(
            p
            and p["enabled"]
            and p["status"] != "已归档"
            and p["revision"] == body.revision,
            "阶段或配置已变化，请刷新",
            409,
        )
        pid = p["id"]
        phase = p["phase"]
        allowed = {r["id"] for r in phase_options(c, team, phase, pid)}
        require(set(body.resources) <= allowed, "只能推荐当前空间可用资源")
        c.execute(
            "DELETE FROM managed_picks WHERE project_id=? AND phase=?", (pid, phase)
        )
        c.executemany(
            "INSERT INTO managed_picks VALUES(?,?,?)",
            [(pid, phase, k) for k in set(body.resources)],
        )
        c.execute("UPDATE managed_projects SET revision=revision+1 WHERE id=?", (pid,))
        c.execute(
            "INSERT INTO managed_history VALUES(?,?,?,?,?,?,?,?)",
            (
                pid,
                p["revision"] + 1,
                user,
                db._now(),
                phase,
                p["status"],
                f"指定 {len(set(body.resources))} 项资源",
                "阶段推荐",
            ),
        )
        return dict(ok=True)


def list_projects(c, team, role):
    return [
        overview(c, team, role, r[0])
        for r in c.execute(
            "SELECT id FROM managed_projects WHERE team=? AND (enabled=1 OR ?='lead') ORDER BY rowid",
            (team, role),
        ).fetchall()
    ]


def overview(c, team, role, pid):
    p = profile(c, team, pid)
    if not p or (not p["enabled"] and role != "lead"):
        return None
    p["history"] = rows(
        c,
        "SELECT * FROM managed_history WHERE project_id=? ORDER BY revision DESC",
        pid,
    )
    options = (
        phase_options(c, team, p["phase"], pid)
        if p["enabled"] and p["status"] != "已归档"
        else []
    )
    p["suggestions"] = [r for r in options if r["picked"] or r["matched"]]
    if role == "lead":
        p["options"] = options
    return p


@router.get("/{team}/projects")
def projects(team: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        shared(c, team)
        role = require(
            c.execute(
                "SELECT role FROM kb_members WHERE team=? AND username=?", (team, user)
            ).fetchone()
        )[0]
        return dict(space_id=team, projects=list_projects(c, team, role))


@router.post("/{team}/projects")
def create(team: str, body: Profile, user=User):
    require(body.name and body.revision == 0, "新项目必须填写名称并使用初始版本", 422)
    return save_profile(team, body, user, create=True)


@router.post("/{team}/ipd")
def save(team: str, body: Profile, project_id: str = "", user=User):
    return save_profile(team, body, user, project_id)


def save_profile(team, body, user, project_id="", create=False):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        shared(c, team)
        require(
            c.execute(
                "SELECT 1 FROM kb_members WHERE team=? AND username=?", (team, user)
            ).fetchone()
        )
        old = None if create else profile(c, team, project_id)
        pid = old["id"] if old else _new_id("ipd")
        name = body.name or (
            old["name"]
            if old
            else c.execute("SELECT name FROM kb_teams WHERE id=?", (team,)).fetchone()[
                0
            ]
        )
        require(not old or old["status"] != "已归档", "请先重新开启项目", 409)
        if (
            old
            and old["enabled"]
            and old["manager"] == user
            and name == old["name"]
            and body.enabled
            and all(
                old[k] == v
                for k, v in body.model_dump(mode="json").items()
                if k in ("manager", "stack", "goal", "repositories")
            )
            and old["start"] == str(body.start or "")
            and old["finish"] == str(body.finish or "")
        ):
            require(
                c.execute(
                    "SELECT 1 FROM kb_members WHERE team=? AND username=? AND role IN ('member','lead')",
                    (team, user),
                ).fetchone()
            )
        else:
            lead(c, team, user)
        require(
            body.revision == (old or {}).get("revision", 0),
            "项目设置已变更，请刷新",
            409,
        )
        require(body.phase in PHASES, "无效的 IPD 阶段", 422)
        require(
            not body.start or not body.finish or body.finish >= body.start,
            "结束日期早于开始日期",
            422,
        )
        require(
            c.execute(
                "SELECT 1 FROM kb_members WHERE team=? AND username=? AND role IN ('member','lead')",
                (team, body.manager),
            ).fetchone(),
            "请选择本空间的负责人",
            422,
        )
        action = "启用" if body.enabled else "关闭"
        if old and old["enabled"] == body.enabled:
            action = "调整设置"
            if old["phase"] != body.phase or old["status"] != body.status:
                require(body.note, "请填写阶段或状态变更说明", 422)
                action = "阶段变更" if old["phase"] != body.phase else "状态变更"
        require(
            not c.execute(
                "SELECT 1 FROM managed_projects WHERE team=? AND name=? AND id<>?",
                (team, name, pid),
            ).fetchone(),
            "本空间已有同名项目",
            409,
        )
        rev = body.revision + 1
        c.execute(
            """INSERT INTO managed_projects(id,team,name,revision,enabled,phase,status,manager,goal,stack,start,finish,repositories)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            name=excluded.name,revision=excluded.revision,enabled=excluded.enabled,phase=excluded.phase,
            status=excluded.status,manager=excluded.manager,goal=excluded.goal,stack=excluded.stack,
            start=excluded.start,finish=excluded.finish,repositories=excluded.repositories""",
            (
                pid,
                team,
                name,
                rev,
                body.enabled,
                body.phase,
                body.status,
                body.manager,
                body.goal,
                body.stack,
                str(body.start or ""),
                str(body.finish or ""),
                json.dumps(body.repositories),
            ),
        )
        c.execute(
            "INSERT INTO managed_history VALUES(?,?,?,?,?,?,?,?)",
            (pid, rev, user, db._now(), body.phase, body.status, body.note, action),
        )
        if (
            not old
            and c.execute(
                "SELECT count(*) FROM managed_projects WHERE team=?", (team,)
            ).fetchone()[0]
            == 1
        ):
            # Old clients allowed phase recommendations before creating an IPD profile.
            c.execute(
                """INSERT INTO managed_assistants SELECT ?,phase,resource,version
                         FROM space_assistants WHERE team=? AND phase<>''""",
                (pid, team),
            )
        # Dropping a repository never silently rebinds the user's directory later.
        for row in rows(
            c,
            """SELECT x.context,d.repository FROM managed_links x LEFT JOIN kb_project_details d
                ON d.context=x.context WHERE x.project_id=?""",
            pid,
        ):
            if (
                not body.enabled
                or row["repository"]
                and row["repository"] not in body.repositories
            ):
                c.execute(
                    "DELETE FROM managed_links WHERE context=?", (row["context"],)
                )
        return dict(revision=rev, project_id=pid, space_id=team)


class Link(Input):
    context: str = ""
    repository: str = ""
    revision: int
    _normalize = field_validator("repository")(canonical)


def attach(c, user, cid, team, repository, project_id=""):
    if team:
        require(
            c.execute(
                "SELECT 1 FROM kb_members WHERE team=? AND username=?", (team, user)
            ).fetchone()
        )
        p = profile(c, team, project_id)
        require(
            p and p["enabled"] and p["status"] != "已归档",
            "空间项目已不可用",
        )
        require(
            not repository or repository in p["repositories"], "仓库与空间不匹配", 409
        )
        c.execute("INSERT OR REPLACE INTO managed_links VALUES(?,?)", (cid, p["id"]))
    else:
        c.execute("DELETE FROM managed_links WHERE context=?", (cid,))


@router.post("/{team}/work-environment")
def connect(team: str, body: Link, project_id: str = "", user=User):
    import space_model

    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        shared(c, team)
        require(
            c.execute(
                "SELECT 1 FROM kb_members WHERE team=? AND username=?", (team, user)
            ).fetchone()
        )
        info = require(profile(c, team, project_id))
        require(info["enabled"] and info["status"] != "已归档")
        pid = info["id"]
        require(info["revision"] == body.revision, "空间设置已变化，请刷新", 409)
        candidates = rows(
            c,
            """SELECT a.id,x.project_id FROM kb_contexts a LEFT JOIN kb_project_details d ON d.context=a.id
          LEFT JOIN managed_links x ON x.context=a.id WHERE a.username=? AND coalesce(d.repository,'')=?
          AND (? <> '' OR x.project_id=? OR a.id=?)""",
            user,
            body.repository,
            body.repository,
            pid,
            body.context,
        )
        if body.context:
            candidates = [
                r
                for r in candidates
                if r["id"] == body.context and r["project_id"] in (None, pid)
            ]
            require(candidates, "原工作环境或仓库已变化", 409)
        bound = [r for r in candidates if r["project_id"] == pid]
        options = bound or [r for r in candidates if not r["project_id"]]
        require(len(options) <= 1, "有多个匹配的工作环境，请在网页编辑时选择空间", 409)
        if options:
            cid = options[0]["id"]
        else:
            cid = _new_id("ctx")
            base = info["name"][:62]
            name = base
            n = 1
            while c.execute(
                "SELECT 1 FROM kb_contexts WHERE username=? AND name=?", (user, name)
            ).fetchone():
                n += 1
                name = f"{base} ({n})"
            c.execute("INSERT INTO kb_contexts VALUES(?,?,?,0)", (cid, user, name))
            c.execute(
                "INSERT INTO kb_project_details VALUES(?,?,'','')",
                (cid, body.repository),
            )
            for g in space_model.recommendations(c, user, visible(c, user)):
                if (
                    g.get("ipd", {}).get("project_id") == pid
                    and g["repository"] == body.repository
                ):
                    c.executemany(
                        "INSERT INTO kb_context_books VALUES(?,?)",
                        [(cid, k) for k in g["libraries"]],
                    )
        attach(c, user, cid, team, body.repository, pid)
        return dict(id=cid, environment_id=cid, project_id=pid, space_id=team)
