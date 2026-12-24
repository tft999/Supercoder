"""Project review metrics from frozen work records and live reference state."""

from contextlib import closing
import json

import project_knowledge as pk
from task_trace import final_checks
from skill_market import current_rule


def maintenance(con, user):
    projects = con.execute(
        """
        SELECT p.id,p.name FROM projects p JOIN share_members m ON m.project_id=p.id
        WHERE m.username=? AND m.role IN ('owner','reviewer')
        AND (EXISTS(SELECT 1 FROM market_rules WHERE project_id=p.id)
          OR EXISTS(SELECT 1 FROM market_references WHERE project_id=p.id))
        ORDER BY p.name,p.id""",
        (user,),
    )
    alerts = []
    for pid, name in projects:
        refs = [
            dict(r)
            for r in con.execute(
                """
            SELECT r.version_id,r.kind,v.number,s.title,x.version_id IS NOT NULL revoked,
                v.id<>s.current_version updated
            FROM market_references r JOIN market_versions v ON v.id=r.version_id
            JOIN market_skills s ON s.id=v.skill_id
            LEFT JOIN market_revocations x ON x.version_id=v.id
            WHERE r.project_id=? ORDER BY s.title,v.number,r.kind""",
                (pid,),
            )
        ]
        decision = current_rule(con, pid, refs)
        invalid = decision and not decision["valid"]
        issues = [r for r in refs if r["revoked"] or r["updated"]]
        if not issues and not invalid:
            continue
        lines = []
        if invalid:
            lines.append("采用规则已失效，请重新确认")
        for r in issues:
            kind = "项目 Wiki" if r["kind"] == "project_wiki" else "原始资料"
            state = "已撤回，请移除引用" if r["revoked"] else "已有新版，仍沿用原引用"
            lines.append(f"{r['title']} v{r['number']} · {kind}{state}")
        alerts.append(
            dict(
                project_id=pid,
                name=name,
                reason="；".join(lines),
                blocking=bool(invalid or any(r["revoked"] for r in issues)),
            )
        )
    for row in con.execute(
        """
        SELECT DISTINCT p.id project_id,p.name,w.id page_id,w.title,s.state
        FROM reuse_events e JOIN projects p ON p.id=e.project_id
        JOIN share_members m ON m.project_id=p.id AND m.username=?
        JOIN shared_versions s ON s.asset_id=e.asset_id AND s.version=e.version
        JOIN wiki_pages w ON w.id=e.derived_page_id AND w.project_id=p.id
        WHERE m.role IN ('owner','reviewer') AND w.access IN ('project','team')
          AND w.status!='withdrawn' AND s.state IN ('withdrawn','superseded')
        ORDER BY p.name,w.title""",
        (user,),
    ):
        state = "已撤回" if row["state"] == "withdrawn" else "已有新版"
        alerts.append(
            dict(
                project_id=row["project_id"],
                name=row["name"],
                page_id=row["page_id"],
                blocking=False,
                reason=f"《{row['title']}》的共享来源{state}，请核对本地内容。",
            )
        )
    return alerts


def report(pid):
    with closing(pk._connect()) as con:
        con.execute("BEGIN")
        versions = {
            r["candidate_id"]: dict(r)
            for r in con.execute(
                """
            SELECT b.candidate_id,v.id,v.number,s.title FROM market_bindings b
            JOIN market_versions v ON v.id=b.version_id JOIN market_skills s ON s.id=v.skill_id
            WHERE b.project_id=?""",
                (pid,),
            )
        }
        rows = con.execute(
            """
            SELECT t.id,t.title,t.outcome,t.completed_at,
                   json_extract(c.packet,'$.acceptance.status') verdict,
                   json_extract(c.packet,'$.events') events
            FROM project_tasks t LEFT JOIN task_consolidations c ON c.task_id=t.id
            WHERE t.project_id=? AND t.task_kind='work' AND t.status='done'
              AND coalesce(c.status,'')!='excluded'
            ORDER BY t.completed_at DESC,t.id LIMIT 100""",
            (pid,),
        )
        tasks, groups = [], {}
        pairs = dict(improved=0, regressed=0, unchanged=0)
        totals = dict(passed=0, failed=0, unverified=0)
        for row in rows:
            task = dict(row)
            events = json.loads(task.pop("events") or "[]")
            verdict = task["verdict"] or "unverified"
            totals[verdict] += 1
            task["verdict"] = verdict
            _, checks = final_checks(events)
            skills = set()
            for event, before in checks.values():
                skills.add(event.get("skill_id"))
                if before is not None:
                    after = event["exit_code"]
                    key = (
                        "unchanged"
                        if bool(before) == bool(after)
                        else "improved"
                        if before
                        else "regressed"
                    )
                    pairs[key] += 1
            task["versions"] = []
            for cid in sorted(skills - {None}):
                if cid in versions:
                    group = groups.setdefault(
                        cid, dict(versions[cid], passed=0, failed=0, unverified=0)
                    )
                    group[verdict] += 1
                    task["versions"].append(group["id"])
            tasks.append(task)
        return dict(
            tasks=tasks, totals=totals, pairs=pairs, versions=list(groups.values())
        )
