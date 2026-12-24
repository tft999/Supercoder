"""Personal work and review inbox. Never inherit project access from platform admin."""

from contextlib import closing
import json

import project_knowledge as pk
import work_review


def inbox(user):
    with closing(pk._connect()) as con:
        con.execute("BEGIN")
        maintenance = work_review.maintenance(con, user)

        def rows(query):
            return [dict(r) for r in con.execute(query, {"user": user})]

        topics = rows("""
            SELECT n.id,n.skill_id,n.topic title,s.title name FROM grounded_notes n
            JOIN market_skills s ON s.id=n.skill_id
            WHERE n.state='pending' AND n.author<>:user ORDER BY n.created_at DESC
        """) if con.execute("SELECT 1 FROM users WHERE username=? AND role='admin'", (user,)).fetchone() else []
        work = rows("""
            SELECT t.id,t.title,t.project_id,p.name,t.status,t.created_at,t.completed_at,
                   c.status consolidation_status,w.state desktop_state
            FROM project_tasks t JOIN projects p ON p.id=t.project_id
            JOIN share_members m ON m.project_id=t.project_id AND m.username=:user
            LEFT JOIN task_consolidations c ON c.task_id=t.id
            LEFT JOIN workspace_activity w ON w.task_id=t.id
            WHERE t.owner=:user AND t.task_kind='work'
            ORDER BY coalesce(nullif(t.completed_at,''),t.created_at) DESC LIMIT 6
        """)
        scope = """ JOIN projects p ON p.id=t.project_id
                    JOIN share_members m ON m.project_id=t.project_id AND m.username=:user
                    AND m.role IN ('owner','reviewer') """
        wiki = rows(
            """SELECT a.id,t.id task_id,t.title,t.project_id,p.name,
               json_extract(a.preview,'$.diff') diff,
               json_extract(a.preview,'$.change.reason') reason,
               json_array_length(c.packet,'$.raw') evidence
               FROM task_proposals a JOIN project_tasks t ON t.id=a.task_id
               JOIN task_consolidations c ON c.task_id=t.id """
            + scope
            + " WHERE a.status='preview' ORDER BY a.created_at DESC"
        )
        shares = rows(
            """SELECT t.asset_id,t.version,t.project_id,p.name,t.public_json,t.digest,t.applicant
               FROM shared_versions t """
            + scope
            + " WHERE t.state='pending' AND t.applicant<>:user ORDER BY t.created DESC"
        )
        drafts = rows(
            """SELECT t.id,t.title,t.project_id,p.name,t.revision
               FROM wiki_pages t """
            + scope
            + """ WHERE t.access IN ('team','project') AND t.status='draft'
               AND t.reviewed_at IS NULL ORDER BY t.updated_at DESC"""
        )
        suggestions = rows(
            """SELECT f.id,f.advice,t.project_id,p.name,t.title,t.id page_id,t.revision,
                      s.state version_state,s.version
               FROM reuse_suggestions f JOIN reuse_events e ON e.id=f.event_id
               JOIN shared_versions s ON s.asset_id=e.asset_id AND s.version=e.version
               JOIN wiki_pages t ON t.id=s.page_id AND s.project_id=t.project_id """
            + scope
            + """ WHERE f.state='pending' AND t.access IN ('team','project')
               ORDER BY f.created DESC"""
        )
        candidates = rows(
            """SELECT t.id,t.title,t.project_id,p.name,t.abstract,
               coalesce(json_extract(nullif(w.report,''),'$.eligible'),0) eligible,m.role
               FROM knowledge_candidates t JOIN wiki_skill_trials w ON w.candidate_id=t.id """
            + scope
            + """ WHERE t.status IN ('proposed','reviewing')
               AND NOT EXISTS(SELECT 1 FROM market_submissions s WHERE s.candidate_id=t.id)
               ORDER BY t.created_at DESC"""
        )
        jobs = rows(
            """SELECT t.id,t.title,t.project_id,p.name,j.message FROM project_tasks t
               JOIN learning_jobs j ON j.task_id=t.id
               JOIN learning_settings s ON s.project_id=t.project_id AND s.consent_id=j.consent_id """
            + scope
            + " WHERE m.role='owner' AND j.state='failed' AND t.status<>'open'"
        )
    for row in shares:
        row["title"] = json.loads(row["public_json"])["alias"]
    return dict(topics=topics, work=work, wiki=wiki, shares=shares, candidates=candidates, jobs=jobs,
                drafts=drafts, suggestions=suggestions, maintenance=maintenance)
