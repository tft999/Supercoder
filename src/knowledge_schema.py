"""Versioned SQLite migrations for the project knowledge store."""

from datetime import datetime, timezone
import json
import sqlite3

VERSION = 9


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if cols and column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION:
        raise RuntimeError(f"Database version {version} is newer than supported version {VERSION}")
    if version == VERSION:
        return
    if version in (1, 2, 3, 4, 5, 6, 7, 8):
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            _review_schema(conn)
            _market_schema(conn)
            conn.execute(f"PRAGMA user_version = {VERSION}")
        return
    # executescript commits an existing transaction, so start inside the script.
    with conn:
        conn.executescript("""
        BEGIN IMMEDIATE;
        CREATE TRIGGER IF NOT EXISTS team_member_on_signup AFTER INSERT ON users
        BEGIN
            INSERT INTO team_members(username, display_name, role, created_at, updated_at)
            VALUES (NEW.username, NEW.username,
                    CASE NEW.role WHEN 'admin' THEN 'admin' ELSE 'employee' END,
                    strftime('%Y-%m-%dT%H:%M:%S+00:00','now'),
                    strftime('%Y-%m-%dT%H:%M:%S+00:00','now'))
            ON CONFLICT(username) DO NOTHING;
        END;
        CREATE TABLE IF NOT EXISTS wiki_commits (token TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS task_events (
            task_id TEXT NOT NULL REFERENCES project_tasks(id), run_id TEXT NOT NULL,
            seq INTEGER NOT NULL, digest TEXT NOT NULL, kind TEXT NOT NULL, exit_code INTEGER,
            raw_id TEXT UNIQUE NOT NULL REFERENCES raw_sources(id), PRIMARY KEY(task_id,run_id,seq));
        CREATE TABLE IF NOT EXISTS task_event_context (
            raw_id TEXT PRIMARY KEY REFERENCES raw_sources(id), context TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS skill_deferrals (
            task_id TEXT PRIMARY KEY REFERENCES project_tasks(id),
            page_id TEXT NOT NULL, revision INTEGER NOT NULL, reason TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS skill_validation_runs (
            candidate_id TEXT PRIMARY KEY REFERENCES wiki_skill_trials(candidate_id),
            task_id TEXT UNIQUE NOT NULL REFERENCES project_tasks(id));
        CREATE TABLE IF NOT EXISTS task_consolidations (
            task_id TEXT PRIMARY KEY REFERENCES project_tasks(id), status TEXT NOT NULL,
            packet TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS task_proposals (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES project_tasks(id),
            status TEXT NOT NULL, preview TEXT NOT NULL, author TEXT NOT NULL,
            created_at TEXT NOT NULL, decision_by TEXT, decided_at TEXT, result TEXT);
        CREATE INDEX IF NOT EXISTS proposals_by_task ON task_proposals(task_id);
        CREATE TABLE IF NOT EXISTS wiki_bases (
            page_id TEXT NOT NULL, revision INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY(page_id,revision));
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            project_type TEXT NOT NULL DEFAULT 'ai_capability',
            process_template TEXT NOT NULL DEFAULT 'team_v1',
            status TEXT NOT NULL DEFAULT 'active',
            owner TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS share_members (
            project_id TEXT REFERENCES projects(id), username TEXT, role TEXT NOT NULL,
            PRIMARY KEY(project_id, username));
        CREATE TABLE IF NOT EXISTS shared_versions (
            asset_id TEXT, version INTEGER, project_id TEXT REFERENCES projects(id), page_id TEXT,
            revision INTEGER, source_hash TEXT, public_json TEXT, digest TEXT, applicant TEXT,
            state TEXT, created TEXT, PRIMARY KEY(asset_id,version), UNIQUE(page_id,version));
        CREATE UNIQUE INDEX IF NOT EXISTS share_current ON shared_versions(asset_id)
            WHERE state='published';
        CREATE TABLE IF NOT EXISTS reuse_events (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            receipt_id TEXT NOT NULL REFERENCES retrieval_receipts(id),
            asset_id TEXT NOT NULL, version INTEGER NOT NULL, actor TEXT NOT NULL,
            action TEXT NOT NULL DEFAULT 'found', note TEXT NOT NULL DEFAULT '',
            derived_page_id TEXT, created_at TEXT NOT NULL, decided_at TEXT,
            UNIQUE(receipt_id,asset_id,version),
            FOREIGN KEY(asset_id,version) REFERENCES shared_versions(asset_id,version));
        CREATE INDEX IF NOT EXISTS reuse_by_project ON reuse_events(project_id,actor);
        CREATE TABLE IF NOT EXISTS reuse_choices (
            event_id TEXT PRIMARY KEY REFERENCES reuse_events(id),
            scenario INTEGER NOT NULL CHECK(scenario > 0), observed TEXT);
        CREATE TABLE IF NOT EXISTS reuse_outcomes (
            event_id TEXT PRIMARY KEY REFERENCES reuse_events(id),
            result TEXT NOT NULL, test_ref TEXT NOT NULL, confirmed_by TEXT NOT NULL,
            created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reuse_suggestions (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES reuse_outcomes(event_id),
            advice TEXT NOT NULL, created TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
            decided_by TEXT, decided_at TEXT, revision INTEGER, raw_id TEXT);
        CREATE TABLE IF NOT EXISTS share_decisions (
            asset_id TEXT, version INTEGER, reviewer TEXT, action TEXT, reason TEXT, decided TEXT);
        CREATE TABLE IF NOT EXISTS project_tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            stage_id INTEGER,
            stage_key TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            agent_session_id TEXT NOT NULL DEFAULT '',
            stage_confidence REAL,
            stage_source TEXT NOT NULL DEFAULT 'human',
            outcome TEXT NOT NULL DEFAULT '',
            completion_summary TEXT NOT NULL DEFAULT '',
            task_kind TEXT NOT NULL DEFAULT 'work',
            knowledge_mode TEXT NOT NULL DEFAULT 'wiki',
            created_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS project_knowledge_spaces (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL UNIQUE REFERENCES projects(id),
            root_ref TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS raw_sources (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            task_id TEXT,
            stage_key TEXT NOT NULL DEFAULT '',
            source_type TEXT NOT NULL,
            content_path TEXT NOT NULL,
            content_digest TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            authority_level TEXT NOT NULL DEFAULT '',
            source_version TEXT NOT NULL DEFAULT '',
            redaction_status TEXT NOT NULL DEFAULT 'unreviewed',
            summary TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS wiki_pages (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            stage_key TEXT NOT NULL,
            path TEXT NOT NULL,
            title TEXT NOT NULL,
            kind TEXT NOT NULL,
            memory_scope TEXT NOT NULL DEFAULT 'long_term',
            authority TEXT NOT NULL DEFAULT 'project',
            authority_ref TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            confidence TEXT NOT NULL DEFAULT 'medium',
            valid_until TEXT,
            supersedes TEXT,
            source_refs_json TEXT NOT NULL DEFAULT '[]',
            topic_key TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            wiki_type TEXT NOT NULL DEFAULT 'untyped',
            up TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            edges_json TEXT NOT NULL DEFAULT '{}',
            derived_from_json TEXT NOT NULL DEFAULT '[]',
            decided_at TEXT,
            content_digest TEXT NOT NULL,
            git_commit TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, path)
        );
        CREATE TABLE IF NOT EXISTS digest_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            raw_ids_json TEXT NOT NULL DEFAULT '[]',
            mode TEXT NOT NULL DEFAULT 'agent_assisted',
            status TEXT NOT NULL,
            proposal_json TEXT NOT NULL DEFAULT '{}',
            applied_pages_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            applied_at TEXT
        );
        CREATE TABLE IF NOT EXISTS stage_consolidations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_key TEXT NOT NULL,
            trigger TEXT NOT NULL DEFAULT 'manual',
            status TEXT NOT NULL,
            packet_json TEXT NOT NULL DEFAULT '{}',
            proposal_json TEXT NOT NULL DEFAULT '{}',
            applied_pages_json TEXT NOT NULL DEFAULT '[]',
            error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            applied_at TEXT
        );
        CREATE TABLE IF NOT EXISTS lint_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            status TEXT NOT NULL,
            issues_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS knowledge_candidates (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            target_resource_type TEXT NOT NULL,
            title TEXT NOT NULL,
            abstract TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT '',
            page_ids_json TEXT NOT NULL DEFAULT '[]',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'proposed',
            proposed_by TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT NOT NULL DEFAULT '',
            review_comment TEXT NOT NULL DEFAULT '',
            resource_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS wiki_skill_trials (
            candidate_id TEXT PRIMARY KEY REFERENCES knowledge_candidates(id),
            snapshot TEXT NOT NULL, report TEXT, active INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS task_skill_pins (
            task_id TEXT NOT NULL REFERENCES project_tasks(id),
            candidate_id TEXT NOT NULL REFERENCES wiki_skill_trials(candidate_id),
            PRIMARY KEY(task_id,candidate_id));
        CREATE TABLE IF NOT EXISTS skill_searches (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES project_tasks(id),
            actor TEXT NOT NULL, epoch INTEGER NOT NULL, decision TEXT NOT NULL,
            fetched TEXT NOT NULL DEFAULT '[]', outcome TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS skill_search_task ON skill_searches(task_id);
        CREATE TABLE IF NOT EXISTS skill_boundaries (
            task_id TEXT NOT NULL REFERENCES project_tasks(id), epoch INTEGER NOT NULL,
            event_count INTEGER NOT NULL, decision TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(task_id,epoch));
        CREATE TABLE IF NOT EXISTS skill_origins (
            candidate_id TEXT PRIMARY KEY REFERENCES wiki_skill_trials(candidate_id),
            kind TEXT NOT NULL, parent TEXT NOT NULL, details TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS wiki_log (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            verb TEXT NOT NULL,
            subject TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_members (
            username TEXT PRIMARY KEY,
            display_name TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT 'employee',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_activity (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            subject_type TEXT NOT NULL DEFAULT 'page',
            subject_id TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS glossary_terms (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            term TEXT NOT NULL,
            definition TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            source_page_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, term)
        );
        CREATE TABLE IF NOT EXISTS team_questions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            question TEXT NOT NULL,
            context TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            owner TEXT NOT NULL DEFAULT '',
            resolved_by_page TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_templates (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'base',
            config_json TEXT NOT NULL DEFAULT '{}',
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_lineage (
            project_id TEXT PRIMARY KEY,
            template_id TEXT NOT NULL DEFAULT '',
            tier TEXT NOT NULL DEFAULT 'variant',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_overlays (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            agent TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, agent)
        );
        CREATE TABLE IF NOT EXISTS schema_documents (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            version INTEGER NOT NULL,
            path TEXT NOT NULL,
            content_digest TEXT NOT NULL,
            changelog TEXT NOT NULL DEFAULT '',
            updated_by TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            source_url TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(project_id, doc_type, version)
        );
        CREATE TABLE IF NOT EXISTS retrieval_receipts (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_key TEXT NOT NULL DEFAULT '',
            task_id TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL DEFAULT '',
            trigger TEXT NOT NULL DEFAULT 'explicit',
            query_text TEXT NOT NULL DEFAULT '',
            query_sha256 TEXT NOT NULL DEFAULT '',
            query_terms_json TEXT NOT NULL DEFAULT '[]',
            scope TEXT NOT NULL DEFAULT '',
            results_json TEXT NOT NULL DEFAULT '[]',
            sufficient INTEGER,
            sufficiency_reason TEXT NOT NULL DEFAULT '',
            missing_topics_json TEXT NOT NULL DEFAULT '[]',
            used_pages_json TEXT NOT NULL DEFAULT '[]',
            feedback_id TEXT NOT NULL DEFAULT '',
            latency_ms REAL,
            actor TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory_gaps (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_key TEXT NOT NULL DEFAULT '',
            task_id TEXT NOT NULL DEFAULT '',
            receipt_id TEXT NOT NULL DEFAULT '',
            gap_type TEXT NOT NULL,
            topic_key TEXT NOT NULL DEFAULT '',
            query_text TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            hits INTEGER NOT NULL DEFAULT 1,
            closed_by_pages_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            closed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS retrieval_chains (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL DEFAULT '',
            question TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            steps INTEGER NOT NULL DEFAULT 0,
            reads INTEGER NOT NULL DEFAULT 0,
            budget INTEGER NOT NULL DEFAULT 15,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE TABLE IF NOT EXISTS memory_feedback (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            receipt_ids_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT 'human',
            outcome TEXT NOT NULL,
            confidence_in_feedback TEXT NOT NULL DEFAULT 'high',
            diagnosis TEXT NOT NULL DEFAULT '',
            page_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS error_book (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            category TEXT NOT NULL,
            phenomenon TEXT NOT NULL DEFAULT '',
            root_cause TEXT NOT NULL DEFAULT '',
            constraint_rule TEXT NOT NULL DEFAULT '',
            verify_method TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            occurrences INTEGER NOT NULL DEFAULT 1,
            affected_json TEXT NOT NULL DEFAULT '[]',
            auto_fixable INTEGER NOT NULL DEFAULT 0,
            severity TEXT NOT NULL DEFAULT 'warning',
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            closed_at TEXT,
            UNIQUE(project_id, fingerprint)
        );
        """)
        for table, column, ddl in [
            ("execution_runs", "project_id", "TEXT"),
            ("execution_runs", "task_id", "TEXT"),
            ("execution_runs", "stage_key", "TEXT"),
            ("usages", "project_id", "TEXT"),
            ("usages", "task_id", "TEXT"),
            ("usages", "stage_key", "TEXT"),
            ("resources", "origin_project_id", "TEXT"),
            ("resources", "origin_candidate_id", "TEXT"),
            ("wiki_pages", "owner", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "wiki_type", "TEXT NOT NULL DEFAULT 'untyped'"),
            ("wiki_pages", "up", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "tags_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("wiki_pages", "edges_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("raw_sources", "feedback_id", "TEXT"),
            ("wiki_pages", "derived_from_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("wiki_pages", "decided_at", "TEXT"),
            ("schema_documents", "source_url", "TEXT NOT NULL DEFAULT ''"),
            ("stage_consolidations", "confirmed_by", "TEXT NOT NULL DEFAULT ''"),
            ("stage_consolidations", "confirmation_note", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "provenance", "TEXT NOT NULL DEFAULT 'observed'"),
            ("wiki_pages", "revision_state", "TEXT NOT NULL DEFAULT 'none'"),
            ("wiki_pages", "aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("wiki_pages", "access", "TEXT NOT NULL DEFAULT 'team'"),
            ("wiki_pages", "reviewed_by", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "reviewed_at", "TEXT"),
            ("wiki_pages", "review_note", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "revision", "INTEGER NOT NULL DEFAULT 0"),
            ("team_members", "expertise_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("retrieval_receipts", "chain_id", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "hop", "INTEGER NOT NULL DEFAULT 0"),
            ("retrieval_receipts", "action", "TEXT NOT NULL DEFAULT 'search'"),
            ("retrieval_receipts", "parent_receipt_id", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "reasoning_note", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "decision", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "tool", "TEXT NOT NULL DEFAULT 'memory_search'"),
            ("project_tasks", "task_kind", "TEXT NOT NULL DEFAULT 'work'"),
            ("project_tasks", "knowledge_mode", "TEXT NOT NULL DEFAULT 'wiki'"),
        ]:
            _ensure_column(conn, table, column, ddl)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS raw_feedback_once "
                     "ON raw_sources(feedback_id) WHERE feedback_id IS NOT NULL")
        _seed_team_members(conn)
        # 移除 IPD 阶段维度：旧数据统一归到项目单作用域（stage_key=""）。
        for table in ("wiki_pages", "raw_sources", "project_tasks", "retrieval_receipts",
                      "memory_gaps", "memory_feedback", "stage_consolidations",
                      "knowledge_candidates", "execution_runs", "usages"):
            if _has_column(conn, table, "stage_key"):
                conn.execute(f"UPDATE {table} SET stage_key='' WHERE stage_key!=''")
        if _has_column(conn, "project_tasks", "stage_id"):
            conn.execute("UPDATE project_tasks SET stage_id=NULL WHERE stage_id IS NOT NULL")
        for row in conn.execute("SELECT id, config_json FROM project_templates").fetchall():
            cfg = json.loads(row["config_json"] or "{}")
            if "stages" in cfg:
                cfg.pop("stages")
                conn.execute("UPDATE project_templates SET config_json=?, updated_at=? WHERE id=?",
                             (json.dumps(cfg, ensure_ascii=False), _now(), row["id"]))
        _review_schema(conn)
        _market_schema(conn)
        conn.execute(f"PRAGMA user_version = {VERSION}")


def _market_schema(conn):
    # Individual DDL statements keep v1/v2 upgrades in the caller's transaction.
    for ddl in (
        """workspace_activity (
            task_id TEXT PRIMARY KEY REFERENCES project_tasks(id),
            session TEXT NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        """delivery_sources (
            task_id TEXT NOT NULL REFERENCES project_tasks(id),
            raw_id TEXT NOT NULL REFERENCES raw_sources(id),
            version_id TEXT NOT NULL REFERENCES market_versions(id),
            kind TEXT NOT NULL, PRIMARY KEY(task_id,version_id,kind))""",
        """project_learning_policy (
            project_id TEXT PRIMARY KEY REFERENCES projects(id),
            consent_id TEXT NOT NULL, options TEXT NOT NULL)""",
        """learning_settings (
            project_id TEXT PRIMARY KEY REFERENCES projects(id), actor TEXT NOT NULL,
            consent_id TEXT NOT NULL, evaluator TEXT NOT NULL, cases TEXT NOT NULL,
            enabled_at TEXT NOT NULL)""",
        """learning_jobs (
            task_id TEXT PRIMARY KEY REFERENCES project_tasks(id),
            project_id TEXT NOT NULL REFERENCES projects(id), consent_id TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'queued', message TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL)""",
        """market_submissions (
            candidate_id TEXT PRIMARY KEY REFERENCES wiki_skill_trials(candidate_id),
            project_id TEXT NOT NULL REFERENCES projects(id), batch_id TEXT NOT NULL,
            actor TEXT NOT NULL, submitted_at TEXT NOT NULL, state TEXT NOT NULL,
            base_version TEXT, packet TEXT NOT NULL, digest TEXT NOT NULL,
            reviewer TEXT, reason TEXT, decided_at TEXT)""",
        """market_skills (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, current_version TEXT NOT NULL,
            origin_project TEXT NOT NULL REFERENCES projects(id), state TEXT NOT NULL)""",
        """market_versions (
            id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES market_skills(id),
            number INTEGER NOT NULL, candidate_id TEXT NOT NULL UNIQUE REFERENCES market_submissions(candidate_id),
            wiki_revision INTEGER NOT NULL, published_at TEXT NOT NULL, UNIQUE(skill_id,number))""",
        """market_wiki (
            skill_id TEXT NOT NULL REFERENCES market_skills(id), revision INTEGER NOT NULL,
            version_id TEXT NOT NULL REFERENCES market_versions(id), body TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(skill_id,revision))""",
        """market_bindings (
            candidate_id TEXT PRIMARY KEY REFERENCES wiki_skill_trials(candidate_id),
            project_id TEXT NOT NULL REFERENCES projects(id), version_id TEXT NOT NULL REFERENCES market_versions(id),
            actor TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id,version_id))""",
        """market_references (
            project_id TEXT NOT NULL REFERENCES projects(id),version_id TEXT NOT NULL REFERENCES market_versions(id),
            kind TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(project_id,version_id,kind))""",
        """market_revocations (
            version_id TEXT PRIMARY KEY REFERENCES market_versions(id),actor TEXT NOT NULL,created_at TEXT NOT NULL)""",
        """market_batches (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), request_key TEXT NOT NULL,
            result TEXT NOT NULL, UNIQUE(project_id,request_key))""",
        """market_rules (
            project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
            sources TEXT NOT NULL, rule TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, revision))""",
        """market_citations (
            page_id TEXT NOT NULL REFERENCES wiki_pages(id), revision INTEGER NOT NULL,
            version_id TEXT NOT NULL REFERENCES market_versions(id),kind TEXT NOT NULL,
            actor TEXT NOT NULL,PRIMARY KEY(page_id,revision,version_id,kind))""",
    ):
        conn.execute("CREATE TABLE IF NOT EXISTS "+ddl)


    _skill_space_schema(conn)


def _skill_space_schema(conn):
    # Keep evidence by reference. The original bytes never move into the market.
    conn.execute("""CREATE TABLE IF NOT EXISTS skill_evidence (
        id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES market_versions(id),
        raw_id TEXT REFERENCES raw_sources(id), exit_code INTEGER, created_at TEXT NOT NULL,
        category TEXT, actor TEXT, UNIQUE(version_id,raw_id))""")
    conn.execute("""CREATE INDEX IF NOT EXISTS skill_evidence_version ON skill_evidence(version_id)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS skill_notes (
        id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES market_skills(id),
        version_id TEXT NOT NULL REFERENCES market_versions(id),
        topic TEXT NOT NULL, base_revision INTEGER NOT NULL, body TEXT NOT NULL,
        evidence TEXT NOT NULL, author TEXT NOT NULL, created_at TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending', reviewer TEXT, decided_at TEXT, reason TEXT)""")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS skill_note_revision
        ON skill_notes(skill_id,topic,base_revision) WHERE state='approved'""")
    conn.execute("""CREATE INDEX IF NOT EXISTS skill_note_queue ON skill_notes(state,skill_id)""")
    # Release checks remain in market_versions, separate from observed skill use.
    conn.execute("DROP TRIGGER IF EXISTS skill_release_evidence")
    work = """INSERT OR IGNORE INTO skill_evidence(id,version_id,raw_id,exit_code,created_at)
        SELECT e.raw_id,b.version_id,e.raw_id,e.exit_code,r.captured_at
        FROM task_consolidations c JOIN project_tasks t ON t.id=c.task_id
        JOIN task_skill_pins p ON p.task_id=t.id
        JOIN market_bindings b ON b.candidate_id=p.candidate_id AND b.project_id=t.project_id
        JOIN wiki_skill_trials w ON w.candidate_id=b.candidate_id
        JOIN json_each(c.packet,'$.skill_feedback') f
        JOIN json_each(f.value,'$.tests') j
        JOIN task_events e ON e.task_id=t.id AND e.raw_id=json_extract(j.value,'$.raw_id')
        JOIN raw_sources r ON r.id=e.raw_id AND r.project_id=t.project_id AND r.task_id=t.id
        WHERE c.status!='excluded' AND t.task_kind='work' AND t.status='done'
          AND e.kind='test' AND e.exit_code=json_extract(j.value,'$.exit_code')
          AND b.candidate_id=json_extract(f.value,'$.candidate_id')
          AND json_extract(w.snapshot,'$.digest')=json_extract(f.value,'$.digest')"""
    conn.execute(work)
    conn.execute("CREATE TRIGGER IF NOT EXISTS skill_work_evidence AFTER INSERT ON task_consolidations BEGIN "
                 + work + " AND c.task_id=NEW.task_id; END")


    import skill_maintainer
    skill_maintainer.schema(conn)


def _review_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS skill_review_settings (
        project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        options TEXT NOT NULL)""")
    _ensure_column(conn, "skill_validation_runs", "plan", "TEXT")


def _has_column(conn, table, column):
    return any(row[1] == column for row in conn.execute(f"PRAGMA table_info({table})"))


def _seed_team_members(conn: sqlite3.Connection) -> None:
    now = _now()
    for username, account_role in conn.execute("SELECT username, role FROM users"):
        display = username
        role = "admin" if account_role == "admin" else "employee"
        conn.execute(
            "INSERT OR IGNORE INTO team_members(username,display_name,role,created_at,updated_at)"
            " VALUES(?,?,?,?,?)", (username, display, role, now, now))
