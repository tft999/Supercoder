"""Shared read policy for the workbench, space references and local clients.

Never convert a recommendation or a reference into a grant. A saved version is
a constraint on selection, not evidence that the caller can still use it.
"""

import json

import space_model


def migrate(c):
    # The legacy table stays authoritative for user-wide and single-scope choices.
    # Absence means inherit. A zero blocks inheritance, even after an upgrade.
    c.execute("""CREATE TABLE IF NOT EXISTS environment_choices(
        context TEXT NOT NULL,skill TEXT NOT NULL,version INTEGER NOT NULL CHECK(version>=0),
        PRIMARY KEY(context,skill))""")
    c.execute(
        "CREATE INDEX IF NOT EXISTS env_by_resource ON environment_choices(skill,context)"
    )
    c.execute("""CREATE TRIGGER IF NOT EXISTS drop_environment_choices AFTER DELETE ON kb_contexts
        BEGIN DELETE FROM environment_choices WHERE context=OLD.id; END""")
    c.execute(
        "CREATE INDEX IF NOT EXISTS assistant_pins_by_resource ON assistant_pins(resource,pinned,agent,version)"
    )
    # Upgrade the two pre-override cleanup triggers in the same transaction.
    # Changing a user default must not clear an independently pinned assistant.
    for name, operation, record, condition in (
        ("forget_assistant", "DELETE", "OLD", "1"),
        (
            "assistant_scope_change",
            "UPDATE OF project",
            "NEW",
            "NEW.project<>'' AND context<>NEW.project",
        ),
    ):
        existing = c.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)
        ).fetchone()
        if existing and "environment_choices" not in existing[0]:
            c.execute(f"DROP TRIGGER {name}")
        c.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} AFTER {operation} ON desk_skill_choices BEGIN
            DELETE FROM desk_assistant_defaults WHERE resource={record}.skill AND {condition}
            AND context IN (SELECT id FROM kb_contexts WHERE username={record}.username)
            AND NOT EXISTS(SELECT 1 FROM environment_choices x WHERE x.context=desk_assistant_defaults.context
                 AND x.skill={record}.skill AND x.version=desk_assistant_defaults.version);
            END""")
    c.execute("""CREATE VIEW IF NOT EXISTS policy_books AS
        SELECT l.id library,l.team recipient FROM kb_libraries l
        WHERE NOT EXISTS(SELECT 1 FROM market_blocks b WHERE b.kind='library' AND b.resource=l.id)
        UNION ALL SELECT g.library,g.team FROM kb_grants g
        WHERE NOT EXISTS(SELECT 1 FROM market_blocks b WHERE b.kind='library' AND b.resource=g.library)""")
    c.execute("""CREATE VIEW IF NOT EXISTS policy_releases AS
        SELECT s.id,s.team,s.name,s.resource_kind kind,s.current,s.listed,s.revision,
               v.version,v.description,v.content,v.files,t.name owner,i.resource_id
        FROM desk_skills s JOIN desk_skill_versions v ON v.skill=s.id
        JOIN kb_teams t ON t.id=s.team
        JOIN resource_identities i ON i.source='team' AND i.source_id=s.id
        WHERE s.current>0 AND v.version>0 AND NOT EXISTS(
          SELECT 1 FROM market_blocks b WHERE b.kind='skill' AND b.resource=s.id)""")
    c.execute("""CREATE VIEW IF NOT EXISTS policy_space_assets AS
        SELECT r.*,r.team recipient,0 external FROM policy_releases r WHERE r.version=r.current
        UNION ALL
        SELECT r.*,x.team,1 FROM space_cap_refs x JOIN policy_releases r
        ON x.resource=r.id AND x.version=r.version AND r.listed=x.version AND r.team<>x.team""")
    c.execute("""CREATE VIEW IF NOT EXISTS policy_selections AS
        SELECT username,skill,version,project FROM desk_skill_choices
        UNION SELECT e.username,x.skill,x.version,e.id FROM environment_choices x
        JOIN kb_contexts e ON e.id=x.context WHERE x.version>0""")


def release(c, user, sid, version, *, offer=False):
    """New adoptions require a current offer. Existing member pins may be older."""
    return c.execute(
        """SELECT r.* FROM policy_releases r
        LEFT JOIN kb_members m ON m.team=r.team AND m.username=?
        WHERE r.id=? AND r.version=? AND
        (r.version=r.listed OR (m.role IS NOT NULL AND (?=0 OR r.version=r.current)))""",
        (user, sid, version, offer),
    ).fetchone()


# Both the public catalog and the editable team directory use these aliases.
# Check the exact published row even for members. Missing versions stay hidden.
OFFER_VERSION = "CASE WHEN :market OR m.role IS NULL THEN r.listed ELSE r.current END"


def offered(c, user, *, market=False, resource_id=""):
    restrict = "AND r.resource_id=:rid" if resource_id else ""
    return [
        dict(r)
        for r in c.execute(
            f"""SELECT r.id,r.name,r.kind,r.team,r.owner,
        r.resource_id,r.version,r.listed,r.revision,r.description,m.role IS NOT NULL member,
        CASE WHEN r.kind!='skill' THEN r.content END config
        FROM policy_releases r LEFT JOIN kb_members m ON m.team=r.team AND m.username=:user
        WHERE r.version={OFFER_VERSION} {restrict} ORDER BY r.name,r.id""",
            dict(user=user, market=market, rid=resource_id),
        )
    ]


def pinned_releases(c, user, agent, version):
    """Resolve all dependencies for one immutable assistant version in one query."""
    return {
        r["id"]: r
        for r in c.execute(
            """SELECT r.* FROM assistant_pins p
            JOIN policy_releases r ON r.id=p.resource AND r.version=p.pinned
            LEFT JOIN kb_members m ON m.team=r.team AND m.username=?
            WHERE p.agent=? AND p.version=? AND (m.role IS NOT NULL OR r.version=r.listed)""",
            (user, agent, version),
        )
    }


def overrides(c, environment):
    return dict(
        c.execute(
            "SELECT skill,version FROM environment_choices WHERE context=?",
            (environment,),
        )
    )


def enabled(c, user, environment="", *, kind="", sid="", full=False):
    return _selections(c, user, environment or "", kind, sid, full)


def defaults(c, user):
    """Legacy settings inventory across scopes, never used for runtime."""
    return _selections(c, user, None, "", "", False)


def _selections(c, user, environment, kind, sid, full):
    if environment:
        space_model.environment(c, user, environment)
    fields = ",r.content,r.files" if full else ""
    return [
        dict(r)
        for r in c.execute(
            f"""
        WITH chosen AS (
          SELECT x.skill,x.version,x.project,CASE WHEN x.project='' THEN 'user' ELSE 'scoped' END origin
          FROM desk_skill_choices x WHERE x.username=:user AND (:env IS NULL OR x.project='' OR x.project=:env)
          AND NOT EXISTS(SELECT 1 FROM environment_choices o WHERE o.context=:env AND o.skill=x.skill)
          UNION ALL
          SELECT skill,version,context,'environment' FROM environment_choices
          WHERE context=:env AND version>0
        )
        SELECT r.id,r.resource_id,r.name,r.kind,r.owner,r.version,r.description,x.project,x.origin{fields}
        FROM chosen x JOIN policy_releases r ON r.id=x.skill AND r.version=x.version
        LEFT JOIN kb_members m ON m.username=:user AND m.team=r.team
        WHERE (m.role IS NOT NULL OR r.version=r.listed)
        AND (:kind='' OR r.kind=:kind) AND (:sid='' OR r.id=:sid)
        ORDER BY x.project DESC,r.name,r.id""",
            dict(user=user, env=environment, kind=kind, sid=sid),
        )
    ]


def resolved(c, user, environment=""):
    """Keep invalid selections visible for repair, but mark them unusable."""
    selected = enabled(c, user, environment)
    valid = set()
    if any(item["kind"] == "agent" for item in selected):
        import assistants

        agents, _ = assistants.choices(c, user, environment)
        valid = {a["id"] for a in agents if a["valid"]}
    for item in selected:
        item["status"] = "manual" if item["kind"] == "mcp" else "ready"
        if item["kind"] == "agent" and item["id"] not in valid:
            item["status"] = "unavailable"
    return selected


def effective(c, user, environment=""):
    return [r for r in resolved(c, user, environment) if r["status"] != "unavailable"]


def fits(row):
    return (
        len(row["content"])
        + sum(len(text) for text in json.loads(row["files"] or "{}").values())
        <= 16000
    )


def prune(c, team):
    # Revoke stale environment pins without accidentally inheriting a different
    # version. Restoring rights later must not resurrect the previous selection.
    c.execute(
        """UPDATE environment_choices AS x SET version=0
        WHERE x.version>0 AND x.skill IN (SELECT id FROM desk_skills WHERE team=?)
        AND NOT EXISTS(SELECT 1 FROM policy_releases r JOIN kb_contexts e ON e.id=x.context
        LEFT JOIN kb_members m ON m.team=r.team AND m.username=e.username
        WHERE r.id=x.skill AND r.version=x.version AND (m.role IS NOT NULL OR r.listed=r.version))""",
        (team,),
    )
    c.execute("""DELETE FROM desk_assistant_defaults AS d WHERE EXISTS(
        SELECT 1 FROM environment_choices x WHERE x.context=d.context AND x.skill=d.resource AND x.version<>d.version)""")
