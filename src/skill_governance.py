"""Read-only lifecycle, advisory review and restore impact for team Skills."""

import json

from fastapi import APIRouter, HTTPException

import db
import market_review
import resource_identity
import skill_assessment
import skill_trials
import team_skills
from library import User, require

router = APIRouter(prefix="/desk/skills")


def decision(health, trial, errors, unavailable=None):
    reject, defer = [], []
    if health == "failed":
        reject.append("必测内容规则未全部通过")
    elif health != "passed":
        defer.append(
            {
                "changed": "内容摘要已变化，请重新冻结契约",
                "outdated": "内容证据已过期，请重跑",
                "pending": "契约尚未运行",
            }.get(health, "缺少适用的内容契约")
        )
    if errors:
        defer.append(f"所选发布版有 {errors} 条未关闭的错误反馈")
    if not trial:
        defer.append(unavailable or "尚无任务对照结果")
    elif not trial["applicable"]:
        defer.extend(trial["recheck"])
    else:
        result = trial["result"]
        if result["status"] != "complete":
            defer.append(
                {
                    "timeout": "任务评测超时",
                    "pending": "任务评测尚未完成",
                    "unavailable": "验证器不可用",
                    "invalid": "逐项证据与计划不符",
                }.get(result["status"], "部分用例缺少有效证据")
            )
        else:
            if result["lost"]:
                reject.append(f"原有能力退化 {len(result['lost'])} 项")
            if result["scores"]["candidate"] < len(result["rows"]):
                reject.append("候选未通过全部任务用例")
            if not trial["plan"]["holdout"]:
                defer.append("缺少独立留出集")
    return dict(
        advice="reject" if reject else "defer" if defer else "accept",
        reasons=reject + defer or ["内容和任务必测项全部通过，含留出用例，未发现退化"],
    )


def evidence(c, sid, version, user, draft, s):
    profile, _ = skill_assessment.package(c, sid, version, user)
    report = skill_assessment.report(c, profile, limit=1)
    contract = next(iter(report["history"]), None)
    health = report["health"]
    failures = []
    if draft:
        # A draft may reuse requirements, never the release's pass/fail result.
        health = "unconfigured"
        if contract and contract["digest"] == profile["digest"]:
            files = {**json.loads(s["files"] or "{}"), "SKILL.md": s["draft"]}
            for index, rule in enumerate(contract["rules"], 1):
                if (
                    rule["path"] not in files
                    or not skill_assessment.evaluate(files, [rule])[0]["passed"]
                ):
                    failures.append(index)
            health = "failed" if failures else "passed"
    try:
        meta, _ = skill_trials.prepare(c, sid, version, user, draft)
        history = skill_trials.history(c, meta, draft, limit=1)["history"]
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        meta, history = dict(reason="评测配置无效，请联系管理员"), []
    trial = history[0] if history else None
    result = trial["result"] if trial and trial["applicable"] else {}
    complete = result.get("status") == "complete"
    return dict(
        **decision(health, trial, profile["open_errors"], meta.get("reason")),
        health=health,
        score=result["scores"]["candidate"] if complete else None,
        total=len(result["rows"]) if complete else None,
        suite=trial["plan"]["suite_digest"] if complete else None,
        errors=profile["open_errors"],
        contract=contract["revision"] if contract else None,
        failed_rules=failures,
        run=trial["id"] if trial else None,
        outcome=result.get("outcome"),
        recheck=trial["recheck"] if trial else [],
        restored_from=profile["restored_from"] if not draft else None,
    )


def impact(c, s, version):
    sid = s["id"]
    agents = [
        dict(r)
        for r in c.execute(
            """SELECT a.name,p.version,p.pinned FROM assistant_pins p
        JOIN policy_releases a ON a.id=p.agent AND a.version=p.version AND a.current=p.version
        WHERE p.resource=? AND a.team=? AND a.kind='agent' ORDER BY a.name""",
            (sid, s["team"]),
        )
    ]
    people = c.execute(
        "SELECT count(DISTINCT username) FROM policy_selections WHERE skill=?", (sid,)
    ).fetchone()[0]
    pins = c.execute(
        "SELECT count(*) FROM environment_choices WHERE skill=? AND version>0", (sid,)
    ).fetchone()[0]
    review = c.execute(
        "SELECT 1 FROM market_reviews WHERE kind='skill' AND resource=? AND state='pending'",
        (sid,),
    ).fetchone()
    return dict(
        agents=agents,
        people=people,
        pins=pins,
        pending_market=bool(review),
        target_agents=sum(a["pinned"] == version for a in agents),
    )


@router.get("/{sid}/governance")
def governance(
    sid: str, revision: int, version: int = 0, draft: bool = False, user=User
):
    with db._cursor() as c:
        c.execute("BEGIN")
        s = team_skills.lookup(c, sid)
        role = team_skills.member(c, s["team"], user)
        require(
            s["resource_kind"] == "skill"
            and (role == "lead" or (role == "member" and user == s["maintainer"]))
        )
        require(not market_review.blocked(c, "skill", sid))
        require(revision == s["revision"], "资源修订已变化，请重新打开详情", 409)
        if draft:
            require(s["state"] == "pending" and team_skills.editable(s, role, user))
            version = s["current"]
        else:
            require(version > 0 and (s["current"] or role == "lead"))
            require(
                c.execute(
                    "SELECT 1 FROM desk_skill_versions WHERE skill=? AND version=?",
                    (sid, version),
                ).fetchone(),
                "版本不存在",
                404,
            )
        last = c.execute(
            "SELECT coalesce(max(version),0) FROM desk_skill_versions WHERE skill=?",
            (sid,),
        ).fetchone()[0]
        rid = resource_identity.lookup(c, "team", sid)
        source = skill_trials.template_source(c, rid)
        lifecycle = dict(
            current=s["current"],
            listed=s["listed"],
            revision=s["revision"],
            state=s["state"]
            if role == "lead" or team_skills.editable(s, role, user)
            else None,
            publication="published" if s["current"] else "retired" if last else "new",
        )
        if s["current"]:
            report = evidence(c, sid, version, user, draft, s)
        else:
            report = dict(
                advice="defer",
                reasons=["当前没有发布基线，请人工核对内容和独立任务结果"],
            )
        return dict(
            **report,
            lifecycle=lifecycle,
            version=version,
            template=source,
            next_version=last + 1,
            restore=bool(
                not draft
                and role == "lead"
                and s["state"] == "idle"
                and version != s["current"]
            ),
            impact=impact(c, s, version) if role == "lead" else None,
        )
