"""Desktop experiments. Write only to a sibling database, never to platform.db."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import Field
import db
import lab_evidence as evidence
import lab_analysis as analysis
import lab_drafts as drafts
from library import Input, User, require, shared

router = APIRouter(prefix="/desk/spaces/{team}/evolution")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(
 team TEXT PRIMARY KEY, revision INTEGER NOT NULL, atoms INTEGER NOT NULL,
 quality INTEGER NOT NULL, destinations TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants(
 team TEXT, project TEXT, actor TEXT, consent TEXT, epoch INTEGER, expires INTEGER,
 PRIMARY KEY(team,project));
CREATE TABLE IF NOT EXISTS contributions(
 team TEXT, task TEXT, project TEXT, actor TEXT, epoch INTEGER, destination TEXT,
 snapshot TEXT, segments TEXT, expires INTEGER, PRIMARY KEY(team,task));
"""


class Revision(Input):
    revision: int = Field(ge=0)


class Settings(Revision):
    atoms: bool
    quality: bool
    destinations: list[str] = Field(default_factory=list, max_length=200)


def role_for(c, team, user):
    shared(c, team)
    return require(
        c.execute(
            "SELECT role FROM kb_members WHERE team=? AND username=?", (team, user)
        ).fetchone()
    )[0]


@contextmanager
def session(team, user, revision=None):
    with db._cursor() as source:
        role_for(source, team, user)
    path = Path(db.DB_PATH).resolve()
    lab = path.with_suffix(".evolution.sqlite")
    write = revision is not None
    try:
        with closing(
            sqlite3.connect(
                lab if write or lab.exists() else ":memory:", uri=True, timeout=3
            )
        ) as c:
            c.row_factory = sqlite3.Row
            c.executescript(SCHEMA + drafts.SCHEMA)
            c.execute("ATTACH DATABASE ? AS platform", (path.as_uri() + "?mode=ro",))
            with c:
                c.execute("BEGIN")
                if write:
                    c.execute(
                        "INSERT OR IGNORE INTO settings VALUES(?,0,0,0,'[]')", (team,)
                    )
                role = role_for(c, team, user)
                projects = [
                    dict(r)
                    for r in c.execute(
                        """SELECT id,name FROM managed_projects
                    WHERE team=? AND enabled=1 AND status!='已归档' ORDER BY name""",
                        (team,),
                    )
                ]
                r = c.execute("SELECT * FROM settings WHERE team=?", (team,)).fetchone()
                state = dict(
                    team=team,
                    role=role,
                    projects=projects,
                    revision=r["revision"] if r else 0,
                    atoms=bool(r and r["atoms"]),
                    quality=bool(r and r["quality"]),
                    destinations=[
                        p["id"]
                        for p in projects
                        if r and p["id"] in json.loads(r["destinations"])
                    ],
                )
                if write:
                    require(role in ("lead", "member"))
                    require(
                        state["revision"] == revision,
                        "实验配置或贡献已变化，请刷新",
                        409,
                    )
                if state["atoms"]:
                    evidence.expire(c, team)
                yield c, state
                # A read can expire a grant. Remove its dependent drafts even
                # when the caller only has access to the viewer summary.
                if write or c.total_changes:
                    drafts.sync(c, state)
                if write:
                    c.execute(
                        "UPDATE settings SET revision=revision+1 WHERE team=?", (team,)
                    )
    except sqlite3.Error as exc:
        raise HTTPException(503, "实验存储暂不可用，其他空间功能不受影响") from exc


@router.get("")
def overview(team: str, user=User):
    with session(team, user) as (c, state):
        if state["atoms"] and state["role"] != "viewer":
            evidence.personal(c, state, user)
            state["targets"] = evidence.targets(c, team)
            drafts.context(c, state)
        if state["atoms"]:
            atoms = analysis.evidence(c, state)
            state["groups"] = analysis.groups(atoms, state["role"] == "viewer")
            if state["role"] != "viewer":
                drafts.sync(c, state, atoms, state["groups"])
        if state["quality"]:
            state["profiles"] = analysis.team_profiles(c, state, user)
            if state["atoms"]:
                state["profiles"] += analysis.history_profiles(c, team, atoms)
                if state["role"] != "viewer":
                    targets = {t["key"]: t for t in state["targets"]}
                    for g in state["groups"]:
                        g["advice"] = analysis.suggest(g, targets)
        return state


@router.post("/settings")
def configure(team: str, body: Settings, user=User):
    with session(team, user, body.revision) as (c, state):
        require(state["role"] == "lead")
        destinations = sorted(set(body.destinations)) if body.atoms else []
        require(
            set(destinations) <= {p["id"] for p in state["projects"]},
            "请选择本空间有效项目",
            422,
        )
        c.execute(
            "UPDATE settings SET atoms=?,quality=?,destinations=? WHERE team=?",
            (body.atoms, body.quality, json.dumps(destinations), team),
        )
        if not body.atoms:
            drafts.configure(c, team, "")
            c.execute("DELETE FROM grants WHERE team=?", (team,))
            c.execute("DELETE FROM contributions WHERE team=?", (team,))
        else:
            c.execute(
                """DELETE FROM contributions WHERE team=? AND destination!=''
              AND destination NOT IN (SELECT value FROM json_each(?))""",
                (team, json.dumps(destinations)),
            )
    return {"ok": True}


class Source(Revision):
    project: str
    enabled: bool


class Segment(Input):
    start: int
    end: int
    topic: str = Field(min_length=2, max_length=80)
    method: str = Field(min_length=2, max_length=800)
    condition: str = Field(default="", max_length=200)
    target: str = ""


class Task(Revision):
    task: str


class Contribution(Task):
    model_grant: str = Field(default="", max_length=64)
    snapshot: str
    destination: str = ""
    segments: list[Segment] = Field(min_length=1, max_length=50)


@router.post("/sources")
def sources(team: str, body: Source, user=User):
    with session(team, user, body.revision) as (c, state):
        evidence.source(c, state, user, body.project, body.enabled)
    return {"ok": True}


@router.get("/tasks/{task}")
def preview(team: str, task: str, user=User):
    with session(team, user) as (c, state):
        return evidence.preview(c, state, user, task)


@router.post("/contribute")
def contribute(team: str, body: Contribution, user=User):
    with session(team, user, body.revision) as (c, state):
        if body.model_grant:
            drafts.context(c, state)
            require(
                body.model_grant == state["model"]["grant"],
                "模型授权已变化，请刷新",
                409,
            )
        evidence.submit(c, state, user, body)
    return {"ok": True}


@router.post("/withdraw")
def withdraw(team: str, body: Task, user=User):
    with session(team, user, body.revision) as (c, state):
        require(
            c.execute(
                "DELETE FROM contributions WHERE team=? AND actor=? AND task=?",
                (team, user, body.task),
            ).rowcount
        )
    return {"ok": True}


class Topic(Input):
    key: str


@router.post("/distill")
def distill(team: str, body: Topic, user=User):
    with session(team, user) as (c, state):
        require(state["atoms"] and state["role"] != "viewer")
        return analysis.distill(analysis.groups(analysis.evidence(c, state)), body.key)


class ModelPolicy(Revision):
    provider: str = Field(max_length=64)


class Generate(Revision):
    key: str
    fingerprint: str
    previous: str


class DeleteDraft(Revision):
    key: str
    id: str


@router.post("/model")
def model_policy(team: str, body: ModelPolicy, user=User):
    with session(team, user, body.revision) as (c, state):
        require(state["role"] == "lead" and state["atoms"])
        drafts.configure(c, team, body.provider)
    return {"ok": True}


@router.post("/draft/preview")
def preview_model(team: str, body: Topic, user=User):
    with session(team, user) as (c, state):
        _, preview = drafts.prepare(c, state, body.key)
        return dict(preview, revision=state["revision"])


@router.post("/draft/generate")
def generate_draft(team: str, body: Generate, user=User):
    with session(team, user) as (c, state):
        require(body.revision == state["revision"], "空间已更新，请重新预览", 409)
        client, preview = drafts.prepare(c, state, body.key)
        require(
            body.fingerprint == preview["fingerprint"]
            and body.previous == preview["previous"],
            "输入或草稿已变化，请重新预览",
            409,
        )
    # Never hold the shared database open while waiting on a provider.
    content = drafts.generate(client, preview)
    with session(team, user, body.revision) as (c, state):
        _, current = drafts.prepare(c, state, body.key)
        require(current == preview, "授权或证据已变化，已丢弃生成结果", 409)
        return drafts.store(c, team, body.key, current, content)


@router.post("/draft/read")
def read_draft(team: str, body: Topic, user=User):
    with session(team, user) as (c, state):
        selection = drafts.inspect(c, state, body.key)
        row = require(
            c.execute(
                "SELECT id,model,created,content FROM lab_drafts WHERE team=? AND topic=? AND fingerprint=?",
                (team, body.key, selection["fingerprint"]),
            ).fetchone(),
            "草稿不存在或已失效",
            404,
        )
        return dict(row, refs=selection["refs"])


@router.post("/draft/delete")
def delete_draft(team: str, body: DeleteDraft, user=User):
    with session(team, user, body.revision) as (c, state):
        require(state["role"] == "lead")
        require(
            c.execute(
                "DELETE FROM lab_drafts WHERE team=? AND topic=? AND id=?",
                (team, body.key, body.id),
            ).rowcount,
            "草稿已变化，请刷新",
            409,
        )
    return {"ok": True}
