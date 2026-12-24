"""Persistent aliases only. Content, permissions and releases stay with their owners."""

SOURCES = {
    "knowledge": "kb_libraries",
    "team": "desk_skills",
    "legacy": "market_skills",
}


def migrate(c):
    # Runs inside the caller's transaction. Existing aliases always win on restart.
    c.execute("""CREATE TABLE IF NOT EXISTS resource_identities(
        source TEXT NOT NULL, source_id TEXT NOT NULL,
        resource_id TEXT NOT NULL UNIQUE DEFAULT ('res_' || lower(hex(randomblob(16)))),
        PRIMARY KEY(source,source_id))""")
    c.execute("""CREATE TABLE IF NOT EXISTS resource_template_origins(
        resource_id TEXT PRIMARY KEY REFERENCES resource_identities(resource_id),
        template_release TEXT NOT NULL)""")
    for source, table in SOURCES.items():
        c.execute(f"""CREATE TRIGGER IF NOT EXISTS register_{table}
            AFTER INSERT ON {table}
            WHEN NOT EXISTS(SELECT 1 FROM resource_identities WHERE source='{source}' AND source_id=NEW.id)
            BEGIN
              INSERT INTO resource_identities(source,source_id) VALUES('{source}',NEW.id);
            END""")
        c.execute(f"""INSERT INTO resource_identities(source,source_id)
            SELECT '{source}',s.id FROM {table} s WHERE NOT EXISTS(
            SELECT 1 FROM resource_identities i WHERE i.source='{source}' AND i.source_id=s.id)""")
    # Only release metadata belongs here. A listing revision is not a book snapshot.
    c.execute("""CREATE VIEW IF NOT EXISTS resource_releases AS
        SELECT i.resource_id, i.resource_id || '@' || v.version AS release_id,
            v.version AS number, NULL AS legacy_version_id, v.created AS published_at, 0 AS revoked
        FROM resource_identities i JOIN desk_skill_versions v ON v.skill=i.source_id
        WHERE i.source='team'
        UNION ALL
        SELECT i.resource_id,i.resource_id || '@' || v.number,v.number,v.id,v.published_at,
            EXISTS(SELECT 1 FROM market_revocations r WHERE r.version_id=v.id)
        FROM resource_identities i JOIN market_versions v ON v.skill_id=i.source_id
        WHERE i.source='legacy'""")


def lookup(c, source, key):
    return c.execute(
        "SELECT resource_id FROM resource_identities WHERE source=? AND source_id=?",
        (source, key),
    ).fetchone()[0]


def identity(resource_id, source, kind, number=None):
    return dict(
        resource_id=resource_id,
        source=source,
        resource_type="tool" if kind == "mcp" else kind,
        release_id=f"{resource_id}@{number}"
        if number and source != "knowledge"
        else None,
    )


def builtin(item):
    return identity("builtin_" + item["id"], "builtin", item["kind"], 1)
