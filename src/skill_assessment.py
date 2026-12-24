"""Advisory, deterministic checks of published team Skill packages."""

import hashlib
import json
import re
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

import db
import market_review
import resource_identity
import team_skills
from library import Input, User, require
from project_knowledge import _new_id

router = APIRouter(prefix="/desk/skills/{sid}/versions/{version}/assessment")
VERIFIER = "package-text/1"


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS skill_contracts(
      id TEXT PRIMARY KEY, release_id TEXT NOT NULL, revision INTEGER NOT NULL,
      digest TEXT NOT NULL, rules TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL,
      UNIQUE(release_id,revision));
    CREATE TABLE IF NOT EXISTS skill_assessments(
      id TEXT PRIMARY KEY, contract TEXT NOT NULL REFERENCES skill_contracts(id),
      verifier TEXT NOT NULL, evidence TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS skill_assessments_contract ON skill_assessments(contract);
    """)


class Rule(Input, extra="forbid"):
    path: str = Field(min_length=1, max_length=160)
    op: Literal["contains", "excludes"]
    text: str = Field(min_length=1, max_length=200)


class Target(Input, extra="forbid"):
    digest: str
    revision: int = Field(ge=0)


class Contract(Target):
    rules: list[Rule] = Field(min_length=1, max_length=16)


def package(c, sid, version, user):
    skill = team_skills.lookup(c, sid)
    role = team_skills.member(c, skill["team"], user)
    require(
        role
        and skill["current"]
        and skill["resource_kind"] == "skill"
        and not market_review.blocked(c, "skill", sid)
    )
    v = require(
        c.execute(
            """SELECT v.*,i.resource_id FROM desk_skill_versions v
        JOIN resource_identities i ON i.source='team' AND i.source_id=v.skill
        WHERE v.skill=? AND v.version=?""",
            (sid, version),
        ).fetchone(),
        "发布版本不存在",
        404,
    )
    files = {**json.loads(v["files"] or "{}"), "SKILL.md": v["content"]}
    canonical = json.dumps(
        files, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    restored = c.execute(
        "SELECT 1 FROM desk_skill_events WHERE skill=? AND version=? AND action='restore'",
        (sid, version),
    ).fetchone()
    origin = re.fullmatch(r"恢复自 v(\d+)", v["note"] or "") if restored else None
    profile = dict(
        **resource_identity.identity(v["resource_id"], "team", "skill", version),
        version=version,
        digest=digest,
        publisher=v["publisher"],
        published=v["created"],
        restored_from=int(origin[1]) if origin else None,
        manage=role == "lead" or (role == "member" and skill["maintainer"] == user),
        verifier=VERIFIER,
    )
    if profile["manage"]:
        profile["open_errors"] = c.execute(
            """SELECT count(*) FROM desk_feedback WHERE team=? AND kind='skill'
            AND resource=? AND version=? AND category='error' AND state!='closed'""",
            (skill["team"], sid, version),
        ).fetchone()[0]
    return profile, files


def evaluate(files, rules):
    evidence = []
    for rule in rules:
        text = files[rule["path"]]
        offset = text.find(rule["text"])
        evidence.append(
            dict(
                passed=(offset >= 0) == (rule["op"] == "contains"),
                line=text.count("\n", 0, offset) + 1 if offset >= 0 else None,
            )
        )
    return evidence


def report(c, profile, *, limit=10):
    history = []
    for row in c.execute(
        """SELECT * FROM skill_contracts WHERE release_id=?
        ORDER BY revision DESC LIMIT ?""",
        (profile["release_id"], limit),
    ):
        contract = dict(row)
        contract["rules"] = json.loads(row["rules"])
        contract["runs"] = [
            dict(dict(run), evidence=json.loads(run["evidence"]))
            for run in c.execute(
                """SELECT * FROM skill_assessments WHERE contract=?
                ORDER BY rowid DESC LIMIT ?""",
                (row["id"], limit),
            )
        ]
        history.append(contract)
    latest = history[0] if history else None
    health = "unconfigured"
    if latest:
        if latest["digest"] != profile["digest"]:
            health = "changed"
        elif not latest["runs"]:
            health = "pending"
        else:
            run = latest["runs"][0]
            evidence = run["evidence"]
            if run["verifier"] != VERIFIER or len(evidence) != len(latest["rules"]):
                health = "outdated"
            else:
                health = "passed" if all(e["passed"] for e in evidence) else "failed"
    return dict(**profile, history=history, health=health)


@router.get("")
def read(sid: str, version: int, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        profile, _ = package(c, sid, version, user)
        return report(c, profile)


def update(sid, version, user, body):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        profile, files = package(c, sid, version, user)
        require(profile["manage"])
        latest = c.execute(
            "SELECT * FROM skill_contracts WHERE release_id=? ORDER BY revision DESC LIMIT 1",
            (profile["release_id"],),
        ).fetchone()
        require(
            body.digest == profile["digest"]
            and body.revision == (latest["revision"] if latest else 0),
            "发布包或契约已变化，请刷新后核对",
            409,
        )
        if isinstance(body, Contract):
            rules = [r.model_dump() for r in body.rules]
            seen = set()
            for r in body.rules:
                require(r.path in files, "请选择该版本已有文件", 422)
                key = (r.path, r.text)
                require(key not in seen, "同一文件的检查文本重复或冲突", 422)
                seen.add(key)
            require(
                not latest
                or latest["digest"] != body.digest
                or json.loads(latest["rules"]) != rules,
                "契约内容未变化",
                409,
            )
            c.execute(
                "INSERT INTO skill_contracts VALUES(?,?,?,?,?,?,?)",
                (
                    _new_id("contract"),
                    profile["release_id"],
                    body.revision + 1,
                    body.digest,
                    json.dumps(rules, ensure_ascii=False),
                    user,
                    db._now(),
                ),
            )
        else:
            require(
                latest and latest["digest"] == body.digest,
                "请先冻结当前发布包的契约",
                409,
            )
            evidence = evaluate(files, json.loads(latest["rules"]))
            c.execute(
                "INSERT INTO skill_assessments VALUES(?,?,?,?,?,?)",
                (
                    _new_id("check"),
                    latest["id"],
                    VERIFIER,
                    json.dumps(evidence),
                    user,
                    db._now(),
                ),
            )
        return report(c, profile)


@router.post("/contract")
def freeze(sid: str, version: int, body: Contract, user=User):
    return update(sid, version, user, body)


@router.post("/run")
def run(sid: str, version: int, body: Target, user=User):
    return update(sid, version, user, body)
