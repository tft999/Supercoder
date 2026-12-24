"""Identity bridge. Old IPD tables are migration inputs, never live mirrors."""

from project_knowledge import _new_id


def migrate(c):
    # executescript commits any preceding initializer. Keep the copy and marker
    # in one transaction, including when two workers start simultaneously.
    c.executescript("""
    BEGIN IMMEDIATE;
    CREATE TABLE IF NOT EXISTS project_migrations(version INTEGER PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS managed_projects(
      id TEXT PRIMARY KEY, team TEXT NOT NULL, name TEXT NOT NULL COLLATE NOCASE,
      legacy_team TEXT UNIQUE, revision INTEGER, enabled INTEGER, phase TEXT, status TEXT,
      manager TEXT, goal TEXT, stack TEXT, start TEXT, finish TEXT, repositories TEXT,
      UNIQUE(team,name), CHECK(legacy_team IS NULL OR legacy_team=team));
    CREATE TABLE IF NOT EXISTS managed_history(
      project_id TEXT, revision INTEGER, actor TEXT, created TEXT, phase TEXT, status TEXT,
      note TEXT, action TEXT, PRIMARY KEY(project_id,revision));
    CREATE TABLE IF NOT EXISTS managed_picks(
      project_id TEXT, phase TEXT, resource TEXT, PRIMARY KEY(project_id,phase,resource));
    CREATE TABLE IF NOT EXISTS managed_links(
      context TEXT PRIMARY KEY, project_id TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS managed_links_project ON managed_links(project_id);
    CREATE TABLE IF NOT EXISTS managed_reviews(
      project_id TEXT, number INTEGER, revision INTEGER, author TEXT, updated TEXT, data TEXT,
      archived TEXT, snapshot TEXT, PRIMARY KEY(project_id,number));
    CREATE TABLE IF NOT EXISTS managed_assistants(
      project_id TEXT, phase TEXT, resource TEXT, version INTEGER, PRIMARY KEY(project_id,phase));
    CREATE VIEW IF NOT EXISTS project_identities AS
      SELECT 'historical' AS source,id AS source_id,id AS project_id,NULL AS space_id FROM projects
      UNION ALL SELECT 'ipd',legacy_team,id,team FROM managed_projects WHERE legacy_team IS NOT NULL
      UNION ALL SELECT 'managed',id,id,team FROM managed_projects;
    """)
    if c.execute("SELECT 1 FROM project_migrations WHERE version=1").fetchone():
        return
    for team, name in c.execute(
        """SELECT p.team,t.name FROM space_ipd p LEFT JOIN kb_teams t ON t.id=p.team"""
    ).fetchall():
        if not name:
            raise ValueError("旧 IPD 项目缺少所属空间，已中止迁移")
        pid = _new_id("ipd")
        c.execute(
            """INSERT INTO managed_projects
            SELECT ?, team, ?, team, revision, enabled, phase, status, manager, goal,
                   stack, start, finish, repositories FROM space_ipd WHERE team=?""",
            (pid, name, team),
        )
        c.execute(
            """INSERT INTO managed_history SELECT ?,revision,actor,created,phase,status,note,action
                     FROM space_ipd_history WHERE team=?""",
            (pid, team),
        )
        c.execute(
            """INSERT INTO managed_reviews SELECT ?,number,revision,author,updated,data,archived,snapshot
                     FROM space_reviews WHERE team=?""",
            (pid, team),
        )
        c.execute(
            "INSERT INTO managed_links SELECT context,? FROM space_context_link WHERE team=?",
            (pid, team),
        )
        c.execute(
            "INSERT INTO managed_picks SELECT ?,phase,resource FROM space_phase_picks WHERE team=?",
            (pid, team),
        )
        c.execute(
            """INSERT INTO managed_assistants SELECT ?,phase,resource,version
                     FROM space_assistants WHERE team=? AND phase<>''""",
            (pid, team),
        )
    for old, new in [
        ("space_ipd_history", "managed_history"),
        ("space_reviews", "managed_reviews"),
        ("space_context_link", "managed_links"),
        ("space_phase_picks", "managed_picks"),
    ]:
        if c.execute(
            f"SELECT (SELECT count(*) FROM {old}) <> (SELECT count(*) FROM {new})"
        ).fetchone()[0]:
            raise ValueError(f"{old} 包含未匹配的项目记录，已中止迁移")
    c.execute("INSERT INTO project_migrations VALUES(1)")
