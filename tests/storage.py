"""Storage regression tests using disposable Git repositories and SQLite files."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import content_repo
import db
import knowledge_schema
import project_knowledge as pk
import wiki_transaction as wt


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(content_repo, "ROOT", self.root))
        self.enterContext(
            patch.object(content_repo, "CONTENT_ROOT", self.root / "content")
        )
        self.enterContext(patch.object(db, "DB_PATH", self.root / "platform.db"))
        self.git("init")
        self.git("config", "user.name", "Storage tests")
        self.git("config", "user.email", "tests@example.invalid")
        self.git("config", "core.autocrlf", "false")
        db.init_db()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, *args]).strip()

    def create(self):
        return pk.create_project("Example", "owner", protected=True)["project"]["id"]

    def test_review_upgrade_from_v1(self):
        import skill_review
        pid = self.create()
        with db._cursor() as c:
            c.execute("DROP TABLE skill_review_settings")
            c.execute("ALTER TABLE skill_validation_runs DROP COLUMN plan")
            c.execute("PRAGMA user_version=1")
        db.init_db()
        self.assertEqual(skill_review.settings(pid), skill_review.DEFAULT)
        options = dict(skill_review.DEFAULT, dynamic=True, scenarios=2)
        skill_review.save(pid, options)
        db.init_db()
        self.assertEqual(skill_review.settings(pid), options)
        with db._cursor() as c:
            c.execute("SELECT plan FROM skill_validation_runs")

    def check_rollback_and_retry(self):
        db.init_db()
        with db._cursor() as c:
            for table in (
                "projects",
                "share_members",
                "project_knowledge_spaces",
                "schema_documents",
            ):
                self.assertEqual(
                    c.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table
                )
        self.assertFalse(wt.journal_path().exists())
        self.assertFalse(any(p.is_file() for p in content_repo.CONTENT_ROOT.rglob("*")))
        self.assertEqual(self.git("status", "--porcelain", "--", "content"), b"")
        pid = self.create()
        self.assertEqual(len(pk.list_projects()), 1)
        self.assertTrue((pk._space_root(pid) / "wiki/index.md").is_file())

    def test_partial_disk_write(self):
        original = wt._replace

        def fail(path, data):
            if path.name == "home.md":
                self.assertTrue(path.with_name("index.md").exists())
                raise OSError("disk full")
            original(path, data)

        with (
            patch.object(wt, "_replace", fail),
            self.assertRaisesRegex(pk.KnowledgeError, "disk full"),
        ):
            self.create()
        self.check_rollback_and_retry()

    def test_first_commit_failure_preserves_unrelated_index(self):
        (self.root / "other").write_text("keep")
        self.git("add", "other")

        def fail(paths, message):
            self.git("add", "--", *paths)
            raise OSError("commit failed")

        with (
            patch.object(pk, "_commit_paths", fail),
            self.assertRaisesRegex(pk.KnowledgeError, "commit failed"),
        ):
            self.create()
        self.check_rollback_and_retry()
        self.assertEqual(self.git("diff", "--cached", "--name-only"), b"other")

    def test_failure_after_git_commit(self):
        original = pk._commit_paths

        def fail(paths, message):
            original(paths, message)
            raise OSError("interrupted")

        with (
            patch.object(pk, "_commit_paths", fail),
            self.assertRaisesRegex(pk.KnowledgeError, "interrupted"),
        ):
            self.create()
        self.check_rollback_and_retry()

    def test_restart_after_hard_exit(self):
        child = subprocess.run(
            [sys.executable, __file__, "--interrupt", self.root], timeout=30
        )
        self.assertEqual(child.returncode, 37)
        self.assertTrue(wt.journal_path().exists())
        self.check_rollback_and_retry()

    def test_failed_migration_can_retry(self):
        with db._cursor() as c:
            c.execute("DROP TRIGGER team_member_on_signup")
            c.execute("PRAGMA user_version = 0")
        with patch.object(
            knowledge_schema,
            "_seed_team_members",
            side_effect=RuntimeError("migration failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "migration failed"):
                db.init_db()
        with db._cursor() as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertIsNone(
                c.execute(
                    "SELECT name FROM sqlite_master WHERE name='team_member_on_signup'"
                ).fetchone()
            )
        db.init_db()
        self.create()

    def test_read_cost(self):
        pid = self.create()
        statements = []
        original = pk._connect

        def trace():
            c = original()
            c.set_trace_callback(statements.append)
            return c

        with patch.object(pk, "_connect", trace):
            pk.get_project(pid)
        self.assertEqual(len(statements), 2, statements)
        self.assertTrue(all(q.lstrip().startswith("SELECT") for q in statements))

    def test_members_and_upgrade(self):
        with db._cursor() as c:
            c.execute("INSERT INTO users VALUES ('admin','','','admin')")
            c.execute("DROP TRIGGER team_member_on_signup")
            c.execute("INSERT INTO users VALUES ('old','','','user')")
            c.execute("PRAGMA user_version = 0")
        db.init_db()
        self.assertEqual(pk.get_member("admin")["role"], "admin")
        self.assertEqual(pk.get_member("old")["role"], "employee")
        with db._cursor() as c:
            c.execute("UPDATE team_members SET role='reviewer' WHERE username='old'")
            c.execute("INSERT INTO users VALUES ('new','','','user')")
        db.init_db()
        self.assertEqual(pk.get_member("old")["role"], "reviewer")
        self.assertEqual(pk.get_member("new")["role"], "employee")
        with db._cursor() as c:
            self.assertEqual(
                c.execute("PRAGMA user_version").fetchone()[0], knowledge_schema.VERSION
            )

    def test_concurrent_creation(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            ids = list(pool.map(lambda _: self.create(), range(3)))
        self.assertEqual(set(ids), {p["id"] for p in pk.list_projects()})
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), b"3")
        self.assertEqual(self.git("status", "--porcelain", "--", "content"), b"")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--interrupt":
        content_repo.ROOT = Path(sys.argv[2])
        content_repo.CONTENT_ROOT = content_repo.ROOT / "content"
        db.DB_PATH = content_repo.ROOT / "platform.db"
        original_commit = pk._commit_paths

        def interrupt(paths, message):
            original_commit(paths, message)
            os._exit(37)

        with patch.object(pk, "_commit_paths", interrupt):
            pk.create_project("Interrupted", "owner", protected=True)
    unittest.main(verbosity=2)
