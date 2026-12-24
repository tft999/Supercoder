"""Read a project task and its evidence and decisions at one SQLite snapshot."""

from contextlib import closing
import json

import project_knowledge as pk
import skill_market
import task_digest
import task_trace


def executions(events):
    # Interleaved runs keep their original positions in the evidence timeline.
    groups = {}
    for index, event in enumerate(events):
        rid = event.get("run_id")
        group = groups.setdefault(rid, dict(run_id=rid, event_indexes=[], tests=0, failures=0))
        group["event_indexes"].append(index)
        if event.get("kind") == "test":
            group["tests"] += 1
            if event.get("exit_code") not in (None, 0):
                group["failures"] += 1
    return list(groups.values())


def revisions(proposals):
    for proposal in proposals:
        result = proposal.get("result") or {}
        for page in result.get("pages") or [result]:
            if page.get("status") == "applied" and page.get("page_id"):
                yield dict(proposal_id=proposal["id"], page_id=page["page_id"],
                           revision=page.get("revision"))


def skill_history(conn, pid, tid):
    """Keep origin and use separate. Never infer a release from a title or current version."""
    created = []
    releases = {}
    for row in conn.execute("""
        SELECT c.id candidate_id,c.title,c.status,
               json_extract(t.report,'$.eligible') eligible,
               json_extract(t.snapshot,'$.sources') sources,
               m.state submission,m.submitted_at,m.decided_at,
               v.id version_id,v.number,v.skill_id,v.published_at,
               s.state market_state,s.current_version,i.resource_id
        FROM skill_origins o
        JOIN knowledge_candidates c ON c.id=o.candidate_id AND c.project_id=?
        JOIN wiki_skill_trials t ON t.candidate_id=c.id
        LEFT JOIN market_submissions m ON m.candidate_id=c.id AND m.project_id=c.project_id
        LEFT JOIN market_versions v ON v.candidate_id=m.candidate_id
        LEFT JOIN market_skills s ON s.id=v.skill_id
        LEFT JOIN resource_identities i ON i.source='legacy' AND i.source_id=s.id
        WHERE o.kind='work' AND o.parent=? ORDER BY c.rowid""", (pid, tid)):
        item = dict(candidate_id=row["candidate_id"], title=row["title"], status=row["status"],
                    eligible=None if row["eligible"] is None else bool(row["eligible"]),
                    submission=row["submission"], submitted_at=row["submitted_at"],
                    decided_at=row["decided_at"], release=None,
                    sources=[dict(page_id=k, revision=v.get("revision"))
                             for k, v in json.loads(row["sources"] or "{}").items()])
        if row["version_id"]:
            item["release"] = releases[row["version_id"]] = release(row)
        created.append(item)

    sources = [source for item in created for source in item["sources"]]
    if sources:
        titles = dict(conn.execute("""
            SELECT id,title FROM wiki_pages
            WHERE project_id=? AND access='team' AND status!='withdrawn'
              AND id IN (SELECT value FROM json_each(?))""",
            (pid, json.dumps([source["page_id"] for source in sources]))))
        for source in sources:
            source["current_title"] = titles.get(source["page_id"])

    counts = skill_market.feedback(conn, releases)
    for vid, info in releases.items():
        info["feedback"] = counts.get(vid, dict(tasks=0, passed=0, failed=0))

    used = []
    for row in conn.execute("""
        SELECT u.used_candidate candidate_id,u.version_id,u.number,u.skill_id,
               s.title,s.state market_state,s.current_version,i.resource_id,v.published_at,
               sum(u.exit_code=0) passed,sum(u.exit_code!=0) failed
        FROM skill_uses u JOIN market_versions v ON v.id=u.version_id
        JOIN market_skills s ON s.id=u.skill_id
        LEFT JOIN resource_identities i ON i.source='legacy' AND i.source_id=s.id
        WHERE u.project_id=? AND u.task_id=?
        GROUP BY u.version_id,u.used_candidate ORDER BY s.title,u.number""", (pid, tid)):
        used.append(dict(candidate_id=row["candidate_id"], title=row["title"],
                         passed=row["passed"], failed=row["failed"], release=release(row)))
    return dict(created=created, used=used)


def release(row):
    return dict(version_id=row["version_id"], number=row["number"], skill_id=row["skill_id"],
                resource_id=row["resource_id"], published_at=row["published_at"],
                current=row["current_version"] == row["version_id"],
                available=row["market_state"] == "live" and bool(row["resource_id"]))


def get(pid, tid):
    with closing(pk._connect()) as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        task = task_trace.read_task(conn, pid, tid)
        trace = task_trace.read_trace(conn, task)
        proposals = task_digest.read_history(conn, tid)
        job = conn.execute("SELECT state FROM learning_jobs WHERE project_id=? AND task_id=?",
                           (pid, tid)).fetchone()
        return dict(task_status=task["status"], trace=trace, proposals=proposals,
                    skills=skill_history(conn, pid, tid),
                    runs=executions(trace.get("events", [])),
                    knowledge=dict(status=trace["status"], learning_state=job[0] if job else None,
                                   revisions=list(revisions(proposals))))
