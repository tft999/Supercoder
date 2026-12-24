"""Advisory paired trials of team Skills. No mutation of release or approval state."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from fastapi import APIRouter
from pydantic import Field

import db
from library import Input, User, require
from project_knowledge import _new_id
import skill_assessment
import team_skills

router = APIRouter(prefix="/desk/skills/{sid}/versions/{version}/trials")
_slots = threading.BoundedSemaphore(2)


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS skill_trials(
      id TEXT PRIMARY KEY, release_id TEXT NOT NULL, draft INTEGER NOT NULL,
      fingerprint TEXT NOT NULL, plan TEXT NOT NULL, actor TEXT NOT NULL,
      created TEXT NOT NULL, result TEXT);
    CREATE INDEX IF NOT EXISTS skill_trials_release ON skill_trials(release_id,draft);
    """)


class Suite(Input, extra="forbid"):
    evaluator: str = Field(min_length=3)
    version: str = Field(min_length=1, max_length=80)
    environment: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    fixed: list[str] = Field(min_length=1, max_length=20)
    holdout: list[str] = Field(default_factory=list, max_length=20)
    public_fixed: bool = False
    packages: bool = False
    timeout: int = Field(default=60, ge=1, le=180)


class Confirm(Input, extra="forbid"):
    fingerprint: str = Field(min_length=64, max_length=64)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def configured(resource, name, files):
    path = os.getenv("SUPERCODER_SKILL_SUITES")
    if path:
        try:
            registry = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            if not isinstance(registry, dict):
                raise ValueError
            if resource in registry:
                suite = Suite.model_validate(registry[resource])
                cases = suite.fixed + suite.holdout
                names = {x.casefold() for x in cases}
                if len(names) != len(cases) or any(
                    not x or len(x) > 160 for x in cases
                ):
                    raise ValueError
                return suite
        except (ValueError, OSError, TypeError):
            require(False, "测试集配置无效，请检查用例是否重复或缺失", 422)
    # Offline reference implementation, restricted to the declarative DOCX policy.
    if name == "offer-docx" and len(files) == 1 and '"operations"' in files["SKILL.md"]:
        try:
            import offer_check

            offer_check.operations(files["SKILL.md"])
        except (ImportError, ValueError, KeyError, TypeError):
            return None
        return Suite(
            evaluator="offer_check:evaluate",
            version="offer-docx/1",
            environment="本地 DOCX",
            model="无模型",
            fixed=list(offer_check.CASES),
            public_fixed=True,
        )
    return None


def template_source(c, resource):
    import assistants
    import resource_identity

    origin = c.execute(
        "SELECT template_release FROM resource_template_origins WHERE resource_id=?",
        (resource,),
    ).fetchone()
    if not origin:
        return None
    for item in assistants.BUILTINS:
        if (
            item["kind"] == "skill"
            and resource_identity.builtin(item)["release_id"] == origin[0]
        ):
            return dict(release=origin[0], digest=digest(item))
    return dict(unavailable=True)


def prepare(c, sid, version, user, draft):
    profile, published = skill_assessment.package(c, sid, version, user)
    s = team_skills.lookup(c, sid)
    can_draft = bool(
        profile["manage"]
        and version == s["current"]
        and s["state"] == "pending"
        and team_skills.editable(s, team_skills.member(c, s["team"], user), user)
    )
    if draft:
        require(can_draft, "待审修订不可用或权限已变化", 403)
    baseline = version if draft else version - 1
    candidate = published
    if draft:
        candidate = {**json.loads(s["files"] or "{}"), "SKILL.md": s["draft"]}
    arms = {"none": {}}
    if baseline:
        arms["baseline"] = (
            published if draft else skill_assessment.package(c, sid, baseline, user)[1]
        )
    arms["candidate"] = candidate
    meta = dict(
        release_id=profile["release_id"], manage=profile["manage"], can_draft=can_draft
    )
    suite = configured(profile["resource_id"], s["name"], candidate)
    if not suite:
        return dict(**meta, reason="尚未为该资源配置独立测试集"), None
    if not suite.packages and any(len(files) > 1 for files in arms.values()):
        return dict(**meta, reason="版本含附件，请配置支持完整发布包的验证器"), None
    plan = dict(
        release_id=profile["release_id"],
        baseline=baseline,
        version=version,
        draft_revision=s["revision"] if draft else None,
        digests={arm: digest(files) for arm, files in arms.items()},
        suite=suite.version,
        environment=suite.environment,
        model=suite.model,
        fixed=len(suite.fixed),
        fixed_labels=suite.fixed if suite.public_fixed else [],
        holdout=len(suite.holdout),
        timeout=suite.timeout,
        calls=len(arms) * (len(suite.fixed) + len(suite.holdout)),
        suite_digest=digest(suite.model_dump()),
        protocol="team-paired/1",
    )
    source = template_source(c, profile["resource_id"])
    if source:
        plan["template"] = source
    request = dict(
        evaluator=suite.evaluator,
        cases=suite.fixed + suite.holdout,
        packages=suite.packages,
        arms=arms,
    )
    return dict(**meta, plan=plan, fingerprint=digest(plan)), request


def summarize(plan, rows):
    count = plan["fixed"] + plan["holdout"]
    arms = set(plan["digests"])
    if (
        not isinstance(rows, list)
        or len(rows) != count
        or any(
            not isinstance(r, dict)
            or set(r) != arms
            or any(type(v) is not bool and v is not None for v in r.values())
            for r in rows
        )
    ):
        return dict(status="invalid")
    if any(None in r.values() for r in rows):
        return dict(status="incomplete", rows=rows)
    base = "baseline" if plan["baseline"] else "none"
    gained = [i + 1 for i, r in enumerate(rows) if not r[base] and r["candidate"]]
    lost = [i + 1 for i, r in enumerate(rows) if r[base] and not r["candidate"]]
    return dict(
        status="complete",
        rows=rows,
        gained=gained,
        lost=lost,
        scores={arm: sum(r[arm] for r in rows) for arm in arms},
        outcome="regressed" if lost else "improved" if gained else "unchanged",
    )


def execute(plan, request):
    try:
        process = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("skill_trial_worker.py"))],
            input=json.dumps(request).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=plan["timeout"],
            check=True,
        )
        return summarize(plan, json.loads(process.stdout))
    except subprocess.TimeoutExpired:
        return dict(status="timeout")
    except (OSError, ValueError, subprocess.CalledProcessError):
        return dict(status="unavailable")


def recheck_reasons(plan, current):
    if not current:
        return ["测试集或验证器不可用"]
    reasons = []
    if current.get("template") != plan.get("template") or current.get(
        "template", {}
    ).get("unavailable"):
        reasons.append("派生模板已变更或不可用")
    if current["digests"] != plan.get("digests"):
        reasons.append("基线或候选发布包已变化")
    if current["suite_digest"] != plan.get("suite_digest"):
        reasons.append("测试集、环境或验证器配置已变化")
    if not reasons and current != plan:
        reasons.append("评测计划已变化")
    return reasons


def history(c, meta, draft, *, limit=10):
    records = []
    for row in c.execute(
        """SELECT * FROM skill_trials WHERE release_id=? AND draft=?
        ORDER BY rowid DESC LIMIT ?""",
        (meta["release_id"], draft, limit),
    ):
        plan = json.loads(row["plan"])
        if draft and plan["draft_revision"] != meta.get("plan", {}).get(
            "draft_revision"
        ):
            continue
        result = json.loads(row["result"]) if row["result"] else dict(status="pending")
        if result["status"] == "complete":
            result = dict(
                summarize(plan, result.get("rows")), elapsed=result.get("elapsed")
            )
        reasons = recheck_reasons(plan, meta.get("plan"))
        if row["fingerprint"] != digest(plan):
            reasons.append("计划摘要不一致")
        records.append(
            dict(
                id=row["id"],
                actor=row["actor"],
                created=row["created"],
                plan=plan,
                result=result,
                applicable=not reasons,
                recheck=reasons,
            )
        )
    return dict(**meta, history=records)


@router.get("")
def preview(sid: str, version: int, draft: bool = False, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        meta, _ = prepare(c, sid, version, user, draft)
        return history(c, meta, draft)


@router.post("")
def compare(sid: str, version: int, body: Confirm, draft: bool = False, user=User):
    require(_slots.acquire(blocking=False), "评测正在运行，请稍后重试", 429)
    try:
        with db._cursor() as c:
            c.execute("BEGIN IMMEDIATE")
            meta, request = prepare(c, sid, version, user, draft)
            require(meta["manage"])
            require(
                request and body.fingerprint == meta["fingerprint"],
                "版本或测试集已变化，请刷新",
                409,
            )
            plan = meta["plan"]
            key = _new_id("trial")
            c.execute(
                "INSERT INTO skill_trials VALUES(?,?,?,?,?,?,?,NULL)",
                (
                    key,
                    meta["release_id"],
                    draft,
                    body.fingerprint,
                    json.dumps(plan),
                    user,
                    db._now(),
                ),
            )
        start = time.monotonic()
        result = execute(plan, request)
        result["elapsed"] = round(time.monotonic() - start, 2)
        with db._cursor() as c:
            c.execute(
                "UPDATE skill_trials SET result=? WHERE id=?", (json.dumps(result), key)
            )
        # Never return a result under stale privileges or a previous plan.
        return preview(sid, version, draft, user)
    finally:
        _slots.release()
