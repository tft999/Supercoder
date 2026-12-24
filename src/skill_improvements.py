"""Shared-space Skill changes. Pin examples and evidence; never publish from this API."""

import json
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

import db
import market_review
import skill_datasets as datasets
import skill_governance
import team_skills as skills
from library import User, require, rows
from project_knowledge import _new_id

router = APIRouter(prefix="/desk/skills/{sid}/improvements")


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS skill_improvements(
      id TEXT PRIMARY KEY, skill TEXT NOT NULL, baseline INTEGER NOT NULL,
      title TEXT NOT NULL, feedback TEXT, task TEXT, sample TEXT NOT NULL,
      state TEXT NOT NULL, revision INTEGER NOT NULL, candidate INTEGER,
      evidence TEXT, released INTEGER, author TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS improvement_skill ON skill_improvements(skill,state);
    CREATE UNIQUE INDEX IF NOT EXISTS improvement_open_feedback ON skill_improvements(feedback)
      WHERE feedback IS NOT NULL AND state NOT IN ('done','cancelled');
    CREATE TABLE IF NOT EXISTS skill_improvement_events(
      proposal TEXT NOT NULL, revision INTEGER NOT NULL, action TEXT NOT NULL,
      actor TEXT NOT NULL, created TEXT NOT NULL, payload TEXT NOT NULL,
      PRIMARY KEY(proposal,revision));
    """)


class New(BaseModel, extra="forbid"):
    revision: int
    title: str = Field(min_length=1, max_length=180)
    feedback: str = ""
    task: str = ""
    dataset: str = ""
    dataset_revision: int = 0
    index: int = Field(default=0, ge=0)
    case: datasets.Case | None = None


class Change(BaseModel, extra="forbid"):
    action: Literal["bind", "verify", "cancel", "review", "reopen"]
    revision: int
    skill_revision: int
    output: str = Field(default="", max_length=5000)
    note: str = Field(default="", max_length=600)


def access(c, sid, user):
    s = skills.lookup(c, sid)
    role = skills.member(c, s["team"], user)
    require(
        s["resource_kind"] == "skill"
        and (role == "lead" or (role == "member" and s["maintainer"] == user))
    )
    require(not market_review.blocked(c, "skill", sid))
    return s, role


def sources(c, s):
    return dict(
        feedback=rows(
            c,
            """SELECT id,version,category,note,state FROM desk_feedback
        WHERE kind='skill' AND team=? AND resource=? AND category NOT IN ('used','helpful')
        ORDER BY rowid DESC""",
            s["team"],
            s["id"],
        ),
        tasks=rows(
            c,
            """SELECT id,version,note,state FROM skill_quality_tasks
        WHERE team=? AND skill=? ORDER BY rowid DESC""",
            s["team"],
            s["id"],
        ),
    )


def samples(c, s):
    for d in datasets.latest(c, s["team"]):
        if s["id"] not in json.loads(d["skills"]):
            continue
        for i, case in enumerate(json.loads(d["cases"])):
            if case["split"] == "fixed":
                yield dict(
                    dataset=d["id"],
                    name=d["name"],
                    dataset_revision=d["revision"],
                    index=i,
                    case=case,
                )


def record(c, p, user, action, **data):
    c.execute(
        "INSERT INTO skill_improvement_events VALUES(?,?,?,?,?,?)",
        (
            p["id"],
            p["revision"],
            action,
            user,
            p["updated"],
            json.dumps(data, ensure_ascii=False),
        ),
    )


def step(c, p, user, action, state, data, **changes):
    # All commands run under BEGIN IMMEDIATE. The history and the state move together.
    fields = dict(p)
    fields.update(changes, state=state, revision=p["revision"] + 1, updated=db._now())
    c.execute(
        """UPDATE skill_improvements SET baseline=:baseline,state=:state,revision=:revision,
       updated=:updated,candidate=:candidate,evidence=:evidence,released=:released WHERE id=:id""",
        fields,
    )
    record(c, fields, user, action, **data)


@router.get("")
def overview(sid: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        s, role = access(c, sid, user)
        can_bind = bool(
            s["current"] and s["state"] == "pending" and skills.editable(s, role, user)
        )
        proposals = rows(
            c,
            "SELECT * FROM skill_improvements WHERE skill=? ORDER BY updated DESC,rowid DESC",
            sid,
        )
        for p in proposals:
            p["sample"] = json.loads(p["sample"])
            p["evidence"] = json.loads(p["evidence"] or "null")
            p["history"] = rows(
                c,
                "SELECT * FROM skill_improvement_events WHERE proposal=? ORDER BY revision",
                p["id"],
            )
            for event in p["history"]:
                data = json.loads(event.pop("payload"))
                # Historical draft packages are only inspectable by space leads.
                if role != "lead":
                    data.pop("snapshot", None)
                event["data"] = data
        return dict(
            proposals=proposals,
            examples=list(samples(c, s)),
            lead=role == "lead",
            revision=s["revision"],
            current=s["current"],
            can_bind=can_bind,
            **sources(c, s),
        )


@router.post("")
def create(sid: str, body: New, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        s, role = access(c, sid, user)
        require(
            s["current"] and s["revision"] == body.revision,
            "发布状态已变更，请重新打开",
            409,
        )
        title = require(body.title.strip(), "请填写改进目标", 422)
        options = sources(c, s)
        for key, ref in (("feedback", body.feedback), ("tasks", body.task)):
            if ref:
                require(
                    any(
                        x["id"] == ref and x["version"] == s["current"]
                        for x in options[key]
                    ),
                    "来源必须属于当前发布版",
                    409,
                )
        if body.feedback:
            require(
                not c.execute(
                    """SELECT 1 FROM skill_improvements WHERE feedback=?
              AND state NOT IN ('done','cancelled')""",
                    (body.feedback,),
                ).fetchone(),
                "反馈已有进行中的提案",
                409,
            )
        key = _new_id("imp")
        if body.case:
            require(role == "lead")
            require(
                body.case.split == "fixed" and not body.dataset,
                "新增回归用例仅限固定集",
                422,
            )
            data = datasets.Dataset(
                name="回归 · " + title[:50] + " · " + key[-8:],
                skills=[sid],
                cases=[body.case],
            )
            saved = datasets.save_revision(c, s["team"], data, user)
            sample = dict(
                dataset=saved["id"],
                dataset_revision=saved["revision"],
                index=0,
                name=data.name,
                case=json.loads(datasets.find(c, s["team"], saved["id"])["cases"])[0],
            )
        else:
            sample = require(
                next(
                    (
                        x
                        for x in samples(c, s)
                        if x["dataset"] == body.dataset
                        and x["dataset_revision"] == body.dataset_revision
                        and x["index"] == body.index
                    ),
                    None,
                ),
                "请重新选择本技能最新评测集中的固定用例",
                409,
            )
        now = db._now()
        c.execute(
            """INSERT INTO skill_improvements
            (id,skill,baseline,title,feedback,task,sample,state,revision,author,updated)
            VALUES(?,?,?,?,?,?,?,'open',1,?,?)""",
            (
                key,
                sid,
                s["current"],
                title,
                body.feedback or None,
                body.task or None,
                json.dumps(sample, ensure_ascii=False),
                user,
                now,
            ),
        )
        record(
            c,
            dict(id=key, revision=1, updated=now),
            user,
            "create",
            version=s["current"],
        )
        return dict(id=key)


def report(c, s, user):
    return skill_governance.evidence(c, s["id"], s["current"], user, True, s)


@router.post("/{key}")
def update(sid: str, key: str, body: Change, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        s, role = access(c, sid, user)
        p = require(
            c.execute(
                "SELECT * FROM skill_improvements WHERE skill=? AND id=?", (sid, key)
            ).fetchone(),
            "提案不存在",
            404,
        )
        require(
            s["revision"] == body.skill_revision and p["revision"] == body.revision,
            "提案或修订已变化，请刷新",
            409,
        )
        op, state = body.action, p["state"]
        data = dict(note=body.note.strip())
        if op in ("cancel", "review", "reopen"):
            require(role == "lead")
            require(data["note"], "请记录复核结论或原因", 422)
        if op in ("bind", "verify"):
            require(
                s["current"]
                and s["state"] == "pending"
                and skills.editable(s, role, user),
                "请先提交可访问的修订",
                409,
            )
        if op == "bind":
            require(state == "open", "当前不能关联修订", 409)
            snap = dict(
                content=s["draft"],
                files=json.loads(s["files"] or "{}"),
                author=s["author"],
                summary=s["summary"],
            )
            step(
                c,
                p,
                user,
                op,
                "verify",
                dict(snapshot=snap, revision=s["revision"], version=s["current"]),
                baseline=s["current"],
                candidate=s["revision"],
                evidence=None,
                released=None,
            )
        elif op in ("verify", "review"):
            require(body.output.strip(), "请填写实际输出", 422)
            sample = json.loads(p["sample"])["case"]
            passed = datasets.grade([sample], [body.output])[0]
            data.update(output=body.output, passed=passed)
            if op == "verify":
                require(
                    state in ("verify", "ready") and p["candidate"] == s["revision"],
                    "请先关联当前修订",
                    409,
                )
                evidence = report(c, s, user)
                data.update(revision=s["revision"], report=evidence)
                step(
                    c,
                    p,
                    user,
                    op,
                    "ready" if passed else "verify",
                    data,
                    evidence=json.dumps(evidence, ensure_ascii=False),
                )
            else:
                require(
                    state == "review" and p["released"], "请复核已发布的关联版本", 409
                )
                data.update(version=p["released"])
                if passed:
                    step(c, p, user, op, "done", data)
                else:
                    step(
                        c,
                        p,
                        user,
                        op,
                        "open",
                        data,
                        baseline=s["current"] or p["released"],
                        candidate=None,
                        released=None,
                        evidence=None,
                    )
            return dict(passed=passed)
        elif op == "cancel":
            require(state in ("open", "verify", "ready"), "当前不能取消", 409)
            step(c, p, user, op, "cancelled", data, candidate=None)
        elif op == "reopen":
            require(state in ("done", "cancelled", "review"), "当前不能重开", 409)
            if p["feedback"]:
                require(
                    not c.execute(
                        """SELECT 1 FROM skill_improvements WHERE feedback=? AND id<>?
                  AND state NOT IN ('done','cancelled')""",
                        (p["feedback"], key),
                    ).fetchone(),
                    "反馈已有其他进行中的提案",
                    409,
                )
            step(
                c,
                p,
                user,
                op,
                "open",
                data,
                candidate=None,
                evidence=None,
                released=None,
            )
        return dict(id=key)


def before_publish(c, s, user, ids):
    bound = c.execute(
        """SELECT * FROM skill_improvements WHERE skill=? AND state IN ('verify','ready')""",
        (s["id"],),
    ).fetchall()
    require(
        {p["id"]: p["revision"] for p in bound} == ids,
        "关联提案已变化，请重新查看待审修订",
        409,
    )
    if bound:
        evidence = report(c, s, user)
        for p in bound:
            require(
                p["candidate"] == s["revision"] and p["state"] == "ready",
                "关联提案尚未通过回归核验",
                409,
            )
            require(
                json.loads(p["evidence"]) == evidence,
                "质量依据已变化，请重新核验提案",
                409,
            )


def changed(c, sid, action, user, version, note):
    # Called after the existing version write, before that transaction commits.
    bound = c.execute(
        """SELECT * FROM skill_improvements WHERE skill=? AND state IN ('verify','ready')""",
        (sid,),
    ).fetchall()
    if not bound:
        return
    s = skills.lookup(c, sid)
    for p in bound:
        if action == "publish":
            step(
                c,
                p,
                user,
                "publish",
                "review",
                dict(version=version, revision=p["candidate"], note=note),
                released=version,
            )
        elif s["revision"] != p["candidate"]:
            step(
                c,
                p,
                user,
                "invalidate",
                "open",
                dict(reason=action, note=note),
                candidate=None,
                evidence=None,
            )
