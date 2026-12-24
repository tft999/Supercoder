"""Space-wide team Skill review. Task assignment never changes resource rights."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field

import db
from library import Input, User, require, shared, rows
from project_knowledge import _new_id
import skill_governance
import skill_trials
import team_skills

router = APIRouter(prefix="/desk/spaces/{team}/quality-center")


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS skill_quality_tasks(
      id TEXT PRIMARY KEY, team TEXT NOT NULL, skill TEXT NOT NULL, version INTEGER NOT NULL,
      assignee TEXT NOT NULL, note TEXT NOT NULL, response TEXT NOT NULL,
      state TEXT NOT NULL, revision INTEGER NOT NULL, actor TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE UNIQUE INDEX IF NOT EXISTS active_skill_task ON skill_quality_tasks(team,skill,version)
      WHERE state IN ('assigned','review');
    CREATE INDEX IF NOT EXISTS skill_tasks_owner ON skill_quality_tasks(team,assignee);
    CREATE TRIGGER IF NOT EXISTS unassign_quality_on_leave AFTER DELETE ON kb_members
    BEGIN
      UPDATE skill_quality_tasks SET assignee='', revision=revision+1
      WHERE team=OLD.team AND assignee=OLD.username AND state IN ('assigned','review');
    END;
    CREATE TRIGGER IF NOT EXISTS unassign_quality_on_demotion AFTER UPDATE OF role ON kb_members
    WHEN NEW.role NOT IN ('lead','member')
    BEGIN
      UPDATE skill_quality_tasks SET assignee='', revision=revision+1
      WHERE team=OLD.team AND assignee=OLD.username AND state IN ('assigned','review');
    END;
    """)


def access(c, team, user):
    shared(c, team)
    role = team_skills.member(c, team, user)
    require(role in ("lead", "member"))
    return role == "lead"


def pending(c, user):
    # Keep home lightweight: no evaluation, task notes or private response content.
    work = {}
    for row in c.execute(
        """SELECT t.team,t.id,s.name,t.version,
          CASE WHEN t.assignee='' THEN 'reassign'
               WHEN t.state='review' THEN 'review' ELSE 'submit' END AS action
        FROM skill_quality_tasks t
        JOIN kb_members m ON m.team=t.team AND m.username=? AND m.role IN ('member','lead')
        JOIN desk_skills s ON s.id=t.skill AND s.team=t.team AND s.resource_kind='skill'
        JOIN policy_releases r ON r.id=t.skill AND r.version=t.version
        WHERE t.state IN ('assigned','review') AND
          ((t.state='assigned' AND t.assignee=m.username)
           OR (m.role='lead' AND (t.state='review' OR t.assignee='')))
        ORDER BY t.updated DESC,t.rowid DESC""",
        (user,),
    ):
        work.setdefault(row["team"], []).append(dict(row))
    return work


def resources(c, team, lead, user, sid=""):
    return c.execute(
        """SELECT s.id,s.name,s.team,s.current,s.revision,s.maintainer,s.state,s.author,i.resource_id
        FROM desk_skills s JOIN resource_identities i ON i.source='team' AND i.source_id=s.id
        WHERE s.team=? AND s.resource_kind='skill' AND (? OR s.maintainer=?)
        AND (?='' OR s.id=?) AND (s.current>0 OR s.state='pending')
        AND NOT EXISTS(SELECT 1 FROM market_blocks WHERE kind='skill' AND resource=s.id)
        ORDER BY s.name""",
        (team, lead, user, sid, sid),
    ).fetchall()


def summary(c, s, user, version, draft=False):
    if not version:
        return dict(
            advice="defer", reasons=["首次发布，需人工核对独立用例"], recheck=[]
        )
    if draft:
        s = team_skills.lookup(c, s["id"])
    return skill_governance.evidence(c, s["id"], version, user, draft, s)


@router.get("")
def overview(team: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        lead = access(c, team, user)
        skills = []
        for s in resources(c, team, lead, user):
            pending = s["state"] == "pending" and (lead or user == s["author"])
            if not s["current"] and not pending:
                continue
            current = summary(c, s, user, s["current"]) if s["current"] else None
            draft = summary(c, s, user, s["current"], True) if pending else None
            skills.append(
                dict(
                    id=s["id"],
                    name=s["name"],
                    version=s["current"],
                    revision=s["revision"],
                    maintainer=s["maintainer"],
                    live=current,
                    draft=draft,
                )
            )
        tasks = rows(
            c,
            """SELECT t.*,s.name,s.current FROM skill_quality_tasks t
            JOIN desk_skills s ON s.id=t.skill AND s.team=t.team AND s.resource_kind='skill'
            JOIN policy_releases r ON r.id=t.skill AND r.version=t.version
            WHERE t.team=? AND (? OR t.assignee=?)
            ORDER BY t.state IN ('assigned','review') DESC,t.updated DESC,t.rowid DESC""",
            team,
            lead,
            user,
        )
        members = (
            [
                r[0]
                for r in c.execute(
                    "SELECT username FROM kb_members WHERE team=? AND role IN ('lead','member') ORDER BY username",
                    (team,),
                )
            ]
            if lead
            else []
        )
        return dict(lead=lead, skills=skills, tasks=tasks, members=members)


@router.get("/{sid}")
def details(team: str, sid: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        lead = access(c, team, user)
        s = require(resources(c, team, lead, user, sid), "资源不可见或权限已变化", 404)[
            0
        ]
        require(s["current"], "尚未发布", 409)
        trend = []
        for row in c.execute(
            "SELECT version,created FROM desk_skill_versions WHERE skill=? ORDER BY version DESC LIMIT 6",
            (sid,),
        ):
            report = summary(c, s, user, row["version"])
            trend.append(
                dict(
                    version=row["version"],
                    created=row["created"],
                    health=report["health"],
                    score=report["score"],
                    total=report["total"],
                    suite=report["suite"],
                    outcome=report["outcome"],
                    errors=report["errors"],
                    recheck=report["recheck"],
                )
            )
        paths = []
        if lead:
            paths = rows(
                c,
                """WITH targets AS (
                SELECT resource,version,'空间默认' project,'' phase FROM space_assistants
                WHERE team=? AND phase=''
                UNION ALL
                SELECT m.resource,m.version,p.name,m.phase FROM managed_assistants m
                JOIN managed_projects p ON p.id=m.project_id
                WHERE p.team=? AND p.enabled=1 AND p.status!='已归档'
            )
            SELECT pin.pinned,a.name agent,a.version,t.project,t.phase
            FROM assistant_pins pin JOIN policy_releases a ON a.id=pin.agent AND a.version=pin.version
            LEFT JOIN targets t ON t.resource=a.id AND t.version=a.version
            WHERE pin.resource=? AND a.team=? AND a.kind='agent' AND a.version=a.current
            ORDER BY a.name,t.project,t.phase""",
                team,
                team,
                sid,
                team,
            )
        return dict(
            version=s["current"],
            trend=trend[::-1],
            paths=paths,
            source=skill_trials.template_source(c, s["resource_id"]),
        )


class Assign(Input, extra="forbid"):
    skill: str
    version: int = Field(gt=0)
    assignee: str = Field(min_length=1)
    note: str = Field(min_length=1, max_length=400)


class Step(Input, extra="forbid"):
    action: Literal["submit", "complete", "cancel", "reassign", "return"]
    revision: int = Field(ge=1)
    response: str = Field(default="", max_length=400)
    assignee: str = ""


def eligible(c, team, name):
    require(
        team_skills.member(c, team, name) in ("lead", "member"),
        "请选择本空间有效成员",
        409,
    )


@router.post("/tasks")
def assign(team: str, body: Assign, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(access(c, team, user))
        eligible(c, team, body.assignee)
        require(
            c.execute(
                """SELECT 1 FROM policy_releases WHERE team=? AND id=?
                AND kind='skill' AND version=? AND version=current""",
                (team, body.skill, body.version),
            ).fetchone(),
            "发布版已变化，请刷新",
            409,
        )
        key = _new_id("quality")
        require(
            c.execute(
                """INSERT OR IGNORE INTO skill_quality_tasks
            VALUES(?,?,?,?,?,?,'','assigned',1,?,?)""",
                (
                    key,
                    team,
                    body.skill,
                    body.version,
                    body.assignee,
                    body.note,
                    user,
                    db._now(),
                ),
            ).rowcount,
            "该版本已有未结任务",
            409,
        )
        return dict(id=key)


@router.post("/tasks/{key}")
def step(team: str, key: str, body: Step, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        lead = access(c, team, user)
        t = require(
            c.execute(
                """SELECT t.* FROM skill_quality_tasks t
            JOIN policy_releases r ON r.team=t.team AND r.id=t.skill AND r.version=t.version
            WHERE t.team=? AND t.id=? AND (? OR t.assignee=?)""",
                (team, key, lead, user),
            ).fetchone(),
            "任务不可见",
            404,
        )
        require(
            t["revision"] == body.revision and t["state"] in ("assigned", "review"),
            "任务已变化，请刷新",
            409,
        )
        owner, response = t["assignee"], t["response"]
        if body.action == "submit":
            require(user == owner)
            require(t["state"] == "assigned", "正在等待复核", 409)
            response = require(body.response, "请填写处理结果", 422)
            state = "review"
        else:
            require(lead)
            if body.action == "reassign":
                eligible(c, team, body.assignee)
                owner = body.assignee
                state = "assigned"
                response = ""
            elif body.action == "cancel":
                state = "cancelled"
            else:
                require(t["state"] == "review", "请先提交处理结果", 409)
                state = "done" if body.action == "complete" else "assigned"
        c.execute(
            """UPDATE skill_quality_tasks SET assignee=?,response=?,state=?,revision=revision+1,
            actor=?,updated=? WHERE id=?""",
            (owner, response, state, user, db._now(), key),
        )
        return dict(id=key, state=state)
