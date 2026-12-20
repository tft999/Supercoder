"""Opt-in local exercise service, isolated from the normal Supercoder database."""

import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
import uvicorn
from fastapi import Request, Depends, HTTPException
from pydantic import BaseModel, Field
import db, content_repo


class Entry(BaseModel):
    action: str
    rules: dict = Field(default_factory=dict)
    note: str = Field(default="", max_length=1500)
    preview_id: str = ""


def build(folder):
    folder.mkdir(parents=True, exist_ok=True)
    content_repo.ROOT = folder
    db.DB_PATH = folder / "platform.db"
    db.SEED_PATH = folder / "no-seed"
    db.CONTENT_ROOT = content_repo.CONTENT_ROOT = folder / "content"
    db.CONTENT_ROOT.mkdir(exist_ok=True)
    if not (folder / ".git").exists():
        for args in [
            ["init"],
            ["config", "user.name", "HTTP Workshop"],
            ["config", "user.email", "workshop@example.invalid"],
        ]:
            subprocess.run(
                ["git", "-C", str(folder), *args], check=True, capture_output=True
            )
    db.init_db()
    from src.app import app
    import knowledge_api, sharing, flow

    with db._cursor() as cursor:
        db._ensure_users_table(cursor)
        if not cursor.execute("SELECT 1 FROM users WHERE username='demo'").fetchone():
            salt = os.urandom(16).hex()
            password = os.urandom(10).hex()
            (folder / "demo.password").write_text(password, "utf8")
            cursor.execute(
                "INSERT INTO users VALUES (?,?,?,?)",
                ("demo", salt, db._make_password_hash(password, salt), "user"),
            )
    session = flow.Session(folder)
    identity = folder / "workshop.identity"
    if not identity.exists() or not db.resolve_api_token(identity.read_text("utf8")):
        identity.write_text(
            db.issue_api_token("demo", "http-workshop")["token"], "utf8"
        )

    @app.post("/workshop")
    def workshop(body: Entry, request: Request):
        if sharing.identity(request) != "demo":
            raise HTTPException(403, "请用本机实训身份")
        return knowledge_api._call(
            session.action, body.action, body.rules, body.note, body.preview_id
        )

    from src.app import mount_web

    mount_web()
    return app
