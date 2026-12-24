"""Space ownership and work contexts. Preserve legacy team IDs and foreign keys."""

from fastapi import HTTPException
import project_knowledge as pk


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS kb_spaces(
        id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('personal','shared')),
        owner TEXT NOT NULL);
    CREATE UNIQUE INDEX IF NOT EXISTS kb_personal ON kb_spaces(owner) WHERE kind='personal';
    CREATE TABLE IF NOT EXISTS kb_requests(
        id TEXT PRIMARY KEY, space TEXT, username TEXT, sender TEXT, kind TEXT, role TEXT,
        UNIQUE(space,username));
    CREATE TABLE IF NOT EXISTS kb_contexts(
        id TEXT PRIMARY KEY, username TEXT, name TEXT COLLATE NOCASE, active INTEGER,
        UNIQUE(username,name));
    CREATE UNIQUE INDEX IF NOT EXISTS kb_one_active ON kb_contexts(username) WHERE active=1;
    CREATE TABLE IF NOT EXISTS kb_project_details(context TEXT PRIMARY KEY,repository TEXT,description TEXT,last_seen TEXT);
    CREATE TABLE IF NOT EXISTS kb_recommendations(team TEXT,repository TEXT,library TEXT,PRIMARY KEY(team,repository,library));
    CREATE TABLE IF NOT EXISTS kb_context_books(
        context TEXT, library TEXT, PRIMARY KEY(context,library));
    CREATE TABLE IF NOT EXISTS kb_grant_details(
        library TEXT, team TEXT, permission TEXT, actor TEXT, updated TEXT,
        PRIMARY KEY(library,team));
    CREATE TABLE IF NOT EXISTS kb_contributions(
        original TEXT, target TEXT, copy_id TEXT UNIQUE, PRIMARY KEY(original,target));
    """)
    # Legacy leads retain their existing rights. The earliest remaining lead can transfer ownership.
    c.execute("""INSERT OR IGNORE INTO kb_spaces
        SELECT t.id,'shared',m.username FROM kb_teams t JOIN kb_members m ON m.team=t.id
        WHERE m.rowid=(SELECT min(rowid) FROM kb_members WHERE team=t.id AND role='lead')""")


def ensure_personal(c, user, prompt):
    if c.execute(
        "SELECT 1 FROM kb_spaces WHERE kind='personal' AND owner=?", (user,)
    ).fetchone():
        return
    c.execute("BEGIN IMMEDIATE")
    sid = pk._new_id("personal")
    if not c.execute(
        "INSERT OR IGNORE INTO kb_spaces VALUES(?,'personal',?)", (sid, user)
    ).rowcount:
        return
    c.execute("INSERT INTO kb_teams VALUES(?,?)", (sid, sid))
    c.execute("INSERT INTO kb_members VALUES(?,?,'lead')", (sid, user))
    lid = pk._new_id("lib")
    c.execute(
        "INSERT INTO kb_libraries VALUES(?,?,?,?)", (lid, sid, "私人笔记", prompt)
    )
    cid = pk._new_id("ctx")
    c.execute("INSERT INTO kb_contexts VALUES(?,?,?,1)", (cid, user, "个人工作"))
    c.execute("INSERT INTO kb_context_books VALUES(?,?)", (cid, lid))


def contexts(c, user, books):
    import space_ipd

    allowed = {b["id"] for b in books}
    result = []
    for r in c.execute(
        "SELECT id,name,active FROM kb_contexts WHERE username=? ORDER BY rowid",
        (user,),
    ):
        ids = [
            i[0]
            for i in c.execute(
                "SELECT library FROM kb_context_books WHERE context=?", (r["id"],)
            )
            if i[0] in allowed
        ]
        meta = c.execute(
            "SELECT * FROM kb_project_details WHERE context=?", (r["id"],)
        ).fetchone()
        result.append(
            dict(
                r,
                environment_id=r["id"],
                ipd=space_ipd.linked(c, user, r["id"]),
                libraries=ids,
                tools=tool_flags(c, user, r["id"]),
                repository=meta["repository"] if meta else "",
                description=meta["description"] if meta else "",
                last_seen=meta["last_seen"] if meta else "",
            )
        )
    return result


def environment(c, user, cid=""):
    row = c.execute(
        "SELECT * FROM kb_contexts WHERE username=? AND "
        + ("id=?" if cid else "active=1"),
        (user, cid) if cid else (user,),
    ).fetchone()
    if not row:
        raise HTTPException(403, "工作环境不存在或账号已切换，请重新关联")
    return row


# Compatibility for callers predating the Environment name.
project = environment


def scoped(c, user, books, cid=""):
    if (
        not cid
        and not c.execute(
            "SELECT 1 FROM kb_contexts WHERE username=? AND active=1", (user,)
        ).fetchone()
    ):
        return []
    cid = environment(c, user, cid)["id"]
    if not tool_flags(c, user, cid)["search"]:
        return []
    selected = {
        r[0]
        for r in c.execute(
            "SELECT library FROM kb_context_books WHERE context=?", (cid,)
        )
    }
    return [b for b in books if b["id"] in selected and b["options"]["agent"]]


def recommendations(c, user, books):
    visible = {b["id"] for b in books if b["options"]["agent"]}
    groups = {}
    for row in c.execute(
        """SELECT r.*,t.name FROM kb_recommendations r JOIN kb_teams t ON t.id=r.team
        JOIN kb_members m ON m.team=r.team WHERE m.username=?
        AND (NOT EXISTS(SELECT 1 FROM managed_projects p WHERE p.team=r.team AND p.status='已归档')
        OR EXISTS(SELECT 1 FROM managed_projects p WHERE p.team=r.team AND p.enabled AND p.status<>'已归档'))""",
        (user,),
    ):
        if row["library"] in visible:
            entry = groups.setdefault(
                (row["team"], row["repository"]),
                dict(
                    team=row["team"],
                    name=row["name"],
                    repository=row["repository"],
                    libraries=[],
                ),
            )
            entry["libraries"].append(row["library"])
    import json

    projects = []
    covered = set()
    for r in c.execute(
        """SELECT p.* FROM managed_projects p JOIN kb_members m ON m.team=p.team
            WHERE p.enabled=1 AND p.status<>'已归档' AND m.username=? ORDER BY p.rowid""",
        (user,),
    ):
        for repo in json.loads(r["repositories"]):
            key = (r["team"], repo)
            covered.add(key)
            projects.append(
                dict(
                    team=r["team"],
                    name=r["name"],
                    repository=repo,
                    libraries=groups.get(key, {}).get("libraries", []),
                    ipd=dict(
                        project_id=r["id"],
                        phase=r["phase"],
                        status=r["status"],
                        revision=r["revision"],
                    ),
                )
            )
    return [g for k, g in groups.items() if k not in covered] + projects


def prune(c):
    # An access loss must not silently reactivate a library on a later rejoin.
    c.execute("""DELETE FROM kb_context_books AS b WHERE NOT EXISTS (
        SELECT 1 FROM kb_contexts x JOIN kb_members m ON x.username=m.username
        JOIN kb_libraries l ON l.id=b.library
        WHERE x.id=b.context AND (m.team=l.team OR EXISTS
        (SELECT 1 FROM kb_grants g WHERE g.library=b.library AND g.team=m.team)))""")


def tool_flags(c, user, cid=""):
    cid = environment(c, user, cid)["id"]
    r = c.execute(
        "SELECT search,artifacts FROM kb_tool_settings s JOIN kb_contexts x ON x.id=s.context WHERE x.username=? AND x.id=?",
        (user, cid),
    ).fetchone()
    return (
        {"search": bool(r[0]), "artifacts": bool(r[1])}
        if r
        else {"search": True, "artifacts": False}
    )
