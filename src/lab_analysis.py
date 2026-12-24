"""Deterministic materialized-on-read summaries. No access to raw event bodies."""

import json
import re
import unicodedata
from collections import defaultdict, Counter
from lab_evidence import digest, epoch, frozen, consent
from library import require


def outcome(events):
    # A different test passing is not evidence that a failure was repaired.
    latest = {}
    failed = False
    for e in events:
        if e["kind"] == "test" and type(e.get("exit_code")) is int:
            key = e.get("check") or e["raw_id"]
            latest[key] = e["exit_code"]
            failed |= bool(e["exit_code"])
    if not latest:
        return "unverified"
    if any(latest.values()):
        return "failed"
    return "recovered" if failed else "passed"


def evidence(c, state):
    team = state["team"]
    atoms = []
    epochs = {}
    for r in c.execute(
        "SELECT * FROM contributions WHERE team=? ORDER BY task", (team,)
    ):
        if r["destination"] and r["destination"] not in state["destinations"]:
            continue
        actor = r["actor"]
        if actor not in epochs:
            epochs[actor] = epoch(c, team, actor)
        if epochs[actor] is None or epochs[actor] != r["epoch"]:
            continue
        row = frozen(c, team, r["actor"], r["task"])
        if not row or row["snapshot"] != r["snapshot"]:
            continue
        data = json.loads(r["segments"])
        grant = consent(c, r["project"])
        allow = bool(grant and grant[0] == data["skill"])
        for s in data["items"]:
            events = row["events"][s["start"] - 1 : s["end"]]
            ids = [e["raw_id"] for e in events]
            if ids != s["refs"]:
                continue
            atoms.append(
                dict(
                    task=r["task"],
                    model_grant=data.get("model_grant", ""),
                    submission=data.get("submission", ""),
                    actor=r["actor"],
                    destination=r["destination"],
                    target=s["target"],
                    topic=s["topic"],
                    condition=s["condition"],
                    method=s["method"],
                    result=outcome(events),
                    ref=digest(team, r["task"], row["snapshot"], ids)[:12],
                    tests=[e for e in events if e["kind"] == "test"] if allow else [],
                )
            )
    return atoms


def features(text):
    words = re.findall(
        r"[\u4e00-\u9fff]|[a-z0-9_+#]+", unicodedata.normalize("NFKC", text).casefold()
    )
    return set(zip(words, words[1:])) or set(words) or {text}


def groups(atoms, viewer=False):
    buckets = defaultdict(list)
    for a in sorted(atoms, key=lambda x: (x["topic"], x["ref"])):
        terms = features(a["topic"])
        choices = buckets[a["destination"], a["target"]]
        for known, items in choices:
            if len(terms & known) / len(terms | known) >= 0.7:
                items.append(a)
                break
        else:
            choices.append((terms, [a]))
    result = []
    for (dest, target), choices in buckets.items():
        for _, items in choices:
            votes = defaultdict(set)
            for a in items:
                votes[a["task"]].add(a["result"])
            failed = sum("failed" in v for v in votes.values())
            passed = sum(
                "failed" not in v and bool(v & {"passed", "recovered"})
                for v in votes.values()
            )
            g = dict(
                key=digest(
                    dest,
                    target,
                    [
                        (a["ref"], a["topic"], a["method"], a["condition"])
                        for a in items
                    ],
                ),
                destination=dest,
                topic=items[0]["topic"],
                members=len({a["actor"] for a in items}),
                tasks=len(votes),
                passed=passed,
                failed=failed,
                unknown=len(votes) - passed - failed,
                count=len(items),
            )
            if not viewer:
                g.update(
                    target=target,
                    items=[
                        {
                            k: a[k]
                            for k in ("ref", "method", "topic", "condition", "result")
                        }
                        for a in items
                    ],
                )
            result.append(g)
    return sorted(result, key=lambda g: (-g["tasks"], g["topic"]))


def distill(all_groups, key):
    group = require(
        next((g for g in all_groups if g["key"] == key), None),
        "证据已变化，请刷新",
        409,
    )
    methods = defaultdict(list)
    for item in group["items"]:
        methods[item["method"], item["condition"], item["result"]].append(item["ref"])
    return dict(
        topic=group["topic"],
        lines=[
            dict(method=m, condition=c, result=r, refs=refs)
            for (m, c, r), refs in methods.items()
        ],
        note="有失败反例，请先复核适用条件"
        if group["failed"]
        else "独立通过任务不足两项，暂作线索"
        if group["passed"] < 2
        else "有重复测试观察，仍需独立验证因果关系",
    )


def advice(action, reason):
    labels = {
        "FIX": "建议修复",
        "DERIVED": "建议派生",
        "CAPTURED": "建议新建",
        "NOOP": "暂不改动",
    }
    return dict(action=action, label=labels[action], reason=reason)


def suggest(g, targets):
    if g["target"] and g["target"] not in targets:
        return advice("NOOP", "关联版本已变更，请复核目标。")
    if g["failed"] or g["passed"] < 2:
        return advice("NOOP", "存在失败反例或独立通过任务不足两项。")
    tested = [i for i in g["items"] if i["result"] in ("passed", "recovered")]
    if g["target"]:
        if len({i["condition"] for i in tested if i["condition"]}) >= 2:
            return advice(
                "DERIVED",
                "同一建议版本出现不同适用条件，请核对父版本、授权和边界。人工关联不代表实际使用。",
            )
        return advice("NOOP", "没有足够的条件差异支持派生。")
    if any(features(t["name"]) == features(g["topic"]) for t in targets.values()):
        return advice("NOOP", "本空间存在同名技能，请先核对覆盖范围。")
    if len({i["method"] for i in tested}) == 1:
        return advice(
            "CAPTURED",
            "多个独立任务报告相同方法且区间测试通过。请先查重并补充独立验证。",
        )
    return advice("NOOP", "方法尚未收敛，请先比较差异。")


def team_profiles(c, state, user):
    team = state["team"]
    profiles = []
    for r in c.execute(
        """SELECT r.id,r.name,r.resource_id,r.version,r.current,s.maintainer,
        EXISTS(SELECT 1 FROM desk_skill_events e WHERE e.skill=r.id AND e.version=r.version AND e.action='restore') restored
        FROM policy_releases r JOIN desk_skills s ON r.id=s.id
        WHERE r.team=? AND r.kind='skill' ORDER BY r.name,r.version DESC""",
        (team,),
    ):
        manage = state["role"] == "lead" or (
            state["role"] == "member" and user == r["maintainer"]
        )
        counts = dict(
            c.execute(
                """SELECT category,count(*) FROM desk_feedback WHERE team=? AND kind='skill'
            AND resource=? AND version=? AND (? OR category IN ('used','helpful')) GROUP BY category""",
                (team, r["id"], r["version"], manage),
            )
        )
        profiles.append(
            dict(
                source="team",
                name=r["name"],
                key=digest(team, r["resource_id"], r["version"]),
                version=r["version"],
                current=r["version"] == r["current"],
                restored=bool(r["restored"]),
                feedback=counts,
                manage=manage,
                advice=advice(
                    "NOOP",
                    "收到错误反馈，请先复现并核对版本。"
                    if counts.get("error")
                    else "反馈无法替代版本实测，暂缺可归因测试。",
                ),
            )
        )
    return profiles


def history_profiles(c, team, atoms):
    reports = {}
    for a in atoms:
        if not a["tests"]:
            continue
        checks = {e["raw_id"]: e for e in a["tests"]}
        ids = list(checks)
        for r in c.execute(
            """SELECT u.id,u.skill_id,u.version_id,u.number,u.current_version
           FROM skill_inputs u JOIN json_each(?) j ON j.value=u.id WHERE u.task_id=?
           AND NOT EXISTS (SELECT 1 FROM market_revocations x WHERE x.version_id=u.version_id)
           ORDER BY j.key""",
            (json.dumps(ids), a["task"]),
        ):
            key = r["version_id"]
            if key not in reports:
                reports[key] = dict(
                    source="history",
                    name="历史技能 " + digest(team, r["skill_id"])[:8],
                    key=digest(team, key),
                    version=r["number"],
                    current=key == r["current_version"],
                    events=defaultdict(dict),
                )
            reports[key]["events"][a["task"]][r["id"]] = checks[r["id"]]
    for p in reports.values():
        events = p.pop("events")
        results = Counter(outcome(t.values()) for t in events.values())
        p.update(
            tasks=len(events),
            checks=sum(map(len, events.values())),
            passed=results["passed"],
            failed=results["failed"],
            recovered=results["recovered"],
        )
        p["advice"] = history_advice(p["current"], p["failed"])
    return sorted(reports.values(), key=lambda p: (p["name"], -p["version"]))


def history_advice(current, failed):
    return (
        advice("FIX", "同一确切版本在多个独立任务中出现失败，请复现并保留通过用例。")
        if current and failed >= 2
        else advice("NOOP", "非当前版本或重复失败证据不足。")
    )
