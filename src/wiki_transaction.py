"""One SQLite transaction and one path-limited Git commit per Wiki operation.

Nested knowledge helpers borrow the connection and stage files in memory. The
undo journal is only for managed project files, never the rest of the worktree.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
import uuid

import content_repo
import db

_local = threading.local()


def active():
    return getattr(_local, "batch", None)


class Borrowed:
    """Nested helpers cannot close or commit the outer transaction."""
    def __init__(self, conn):
        self.execute = conn.execute

    def commit(self):
        pass

    def close(self):
        pass


def read_text(path):
    tx = active()
    if tx and path in tx.files:
        return tx.files[path].decode("utf8")
    return path.read_text("utf8") if path.exists() else ""


def _replace(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".wiki-"+uuid.uuid4().hex)
    try:
        with tmp.open("xb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _git(*args):
    return subprocess.run(["git","--literal-pathspecs","-C",str(content_repo.ROOT),*args],
                          check=True,capture_output=True).stdout


def _checked(path):
    root = Path(content_repo.CONTENT_ROOT).resolve() / "projects"
    path = path.absolute()
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError("invalid project file path")
    return path.relative_to(content_repo.ROOT).as_posix()


def journal_path():
    return Path(db.DB_PATH).with_suffix(".wiki-undo.json")


def recover_if_pending(conn):
    """A second check under the writer lock avoids racing an active batch."""
    if journal_path().exists():
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            recover(conn)


def recover(conn):
    journal = journal_path()
    if not journal.exists():
        return
    record = json.loads(journal.read_text("utf8"))
    if conn.execute("SELECT 1 FROM wiki_commits WHERE token=?", (record["token"],)).fetchone():
        journal.unlink()
        return
    paths = record["files"]
    # Refuse to restore over a later manual edit.
    for name, item in paths.items():
        p = Path(content_repo.ROOT)/name
        if _checked(p) != name:
            raise ValueError("invalid recovery path")
        current = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
        if current not in (item["before"],item["after"]):
            raise RuntimeError("manual changes detected during recovery: "+name)
    for name,item in paths.items():
        p = Path(content_repo.ROOT)/name
        if item["old"] is None:
            p.unlink(missing_ok=True)
        else:
            _replace(p,base64.b64decode(item["old"]))
    if record.get("git_started"):
        staged = _git("diff", "--cached", "--no-renames", "--name-only", "-z", "--", *paths)
        if staged:
            # Path-limited reset also works before the repository's first commit.
            _git("reset", "-q", "--", *staged.decode().rstrip("\0").split("\0"))
    # If Git succeeded but SQLite didn't, preserve history with a compensating commit.
    changed = _git("diff", "--no-renames", "--name-only", "-z", "--", *paths)
    if changed:
        tracked = changed.decode().rstrip("\0").split("\0")
        _git("add", "-A", "--", *tracked)
        _git("commit", "-m", "knowledge: restore interrupted "+record["token"], "--", *tracked)
    journal.unlink()


class Batch:
    def __init__(self, conn):
        self.connection = Borrowed(conn)
        self.files = {}
        self.token = "pending-"+uuid.uuid4().hex
        self.message = ""

    def flush(self, conn, commit):
        if not self.files:
            return ""
        files = {}
        for path,new in self.files.items():
            name = _checked(path)
            old = path.read_bytes() if path.exists() else None
            if old == new:
                continue
            files[name] = dict(old=base64.b64encode(old).decode() if old is not None else None,
                               before=hashlib.sha256(old).hexdigest() if old is not None else None,
                               after=hashlib.sha256(new).hexdigest())
        if not files:
            return _git("rev-parse","HEAD").decode().strip()
        if _git("status","--porcelain","--",*files):
            raise RuntimeError("managed files have uncommitted edits; reconcile them first")
        journal = journal_path()
        record = dict(token=self.token, files=files, git_started=True)
        _replace(journal,json.dumps(record).encode())
        for path,data in self.files.items():
            if _checked(path) in files:
                _replace(path,data)
        sha = commit([Path(content_repo.ROOT)/n for n in files],self.message)
        if not sha:
            raise RuntimeError("missing Git commit")
        conn.execute("INSERT INTO wiki_commits(token) VALUES (?)",(self.token,))
        return sha


def execute(conn, func, commit):
    try:
        conn.execute("BEGIN IMMEDIATE")
        recover(conn)
        tx = _local.batch = Batch(conn)
        try:
            result = func()
            sha = tx.flush(conn,commit)
            if sha:
                conn.execute("UPDATE wiki_pages SET git_commit=? WHERE git_commit=?", (sha,tx.token))
                if isinstance(result,dict) and result.get("git_commit")==tx.token:
                    result["git_commit"] = sha
            conn.commit()
        except BaseException:
            # Keep the SQLite writer lock until rollback of the files finishes.
            if conn.in_transaction:
                conn.execute("DELETE FROM wiki_commits WHERE token=?", (tx.token,))
                recover(conn)
            raise
        if journal_path().exists():
            # Another process may already have started the next write.
            conn.execute("BEGIN IMMEDIATE")
            recover(conn)
            conn.commit()
        return result
    finally:
        _local.batch = None
        conn.close()
