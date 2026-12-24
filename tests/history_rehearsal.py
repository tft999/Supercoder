"""Audit a quiescent SQLite database read-only. Migrate a private, temporary backup twice."""

import sys
from contextlib import closing
from pathlib import Path
from collections import Counter
import sqlite3
import hashlib
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").digest()


def run_check(path):
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise RuntimeError("Use a consistent offline SQLite backup")
    before = fingerprint(path)
    with TemporaryDirectory() as td:
        folder = Path(td)
        clone = folder / "platform.db"
        with (
            closing(
                sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
            ) as src,
            closing(sqlite3.connect(clone)) as dest,
        ):
            src.backup(dest)
        sys.path.insert(0, str(ROOT / "src"))
        import db
        import content_repo
        import resource_policy as policy

        db.DB_PATH = clone
        content_repo.ROOT = folder
        content_repo.CONTENT_ROOT = folder / "content"
        content_repo.CONTENT_ROOT.mkdir()
        with db._cursor() as c:
            tables = [
                t
                for (t,) in c.execute(
                    "select name from sqlite_master where type='table' and name not like 'sqlite_%'"
                )
                if t not in {"api_tokens", "users"}
            ]
            columns = {
                t: ",".join(
                    quote(r[1]) for r in c.execute(f"pragma table_info({quote(t)})")
                )
                for t in tables
            }

            def snapshot(c):
                return {
                    t: Counter(
                        tuple(row)
                        for row in c.execute(f"select {fields} from {quote(t)}")
                    )
                    for t, fields in columns.items()
                }

            old = snapshot(c)
            environments = list(c.execute("select username,id from kb_contexts"))

            def legacy(user, env):
                return set(
                    map(
                        tuple,
                        c.execute(
                            """select s.id,x.version from desk_skill_choices x join desk_skills s on s.id=x.skill
                join desk_skill_versions v on v.skill=x.skill and v.version=x.version
                left join kb_members m on m.team=s.team and m.username=x.username
                where x.username=? and (x.project='' or x.project=?) and s.current>0 and (m.role is not null or s.listed=x.version)
                and not exists(select 1 from market_blocks b where b.kind='skill' and b.resource=s.id)""",
                            (user, env),
                        ),
                    )
                )

            if "environment_choices" in tables and old["environment_choices"]:
                raise ValueError("This baseline is only for pre-override databases")
            expected = {(u, e): legacy(u, e) for u, e in environments}
        for n in (1, 2):
            db.init_db()
            with db._cursor() as c:
                now = snapshot(c)
                changed = [t for t in old if old[t] != now[t]]
                assert not changed, changed
                assert c.execute("pragma integrity_check").fetchone()[0] == "ok"
                assert not c.execute("pragma foreign_key_check").fetchall()
                for (u, e), prior in expected.items():
                    assert {
                        (row["id"], row["version"]) for row in policy.enabled(c, u, e)
                    } == prior
                identities = set(
                    map(tuple, c.execute("select * from resource_identities"))
                )
                projects = set(
                    map(tuple, c.execute("select * from project_identities"))
                )
                if n == 1:
                    initial = identities, projects
                else:
                    assert initial == (identities, projects)
                plan = c.execute(
                    "explain query plan SELECT agent,version FROM assistant_pins WHERE resource=? AND pinned<>?",
                    ("example", 1),
                ).fetchall()
                print(
                    "pass",
                    n,
                    "tables",
                    len(old),
                    "rows",
                    sum(sum(t.values()) for t in old.values()),
                    "environments",
                    len(expected),
                    "resources",
                    len(identities),
                    "projects",
                    len(projects),
                    "integrity OK",
                )
                print("plan", plan[0][-1])
    assert before == fingerprint(path)
    print(
        "PASS source unchanged, original columns and rows, scopes, versions, identities and foreign keys"
    )


if __name__ == "__main__":
    run_check(Path(sys.argv[1]).resolve(strict=True))
