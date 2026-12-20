"""Single-process local launcher. Each mode owns its SQLite and Git history."""

import argparse
from getpass import getpass
import os
from pathlib import Path
import secrets
import subprocess
import sys

import uvicorn

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "dsh/workshop")]

import db
import content_repo


def team(folder):
    folder.mkdir(parents=True, exist_ok=True)
    content_repo.ROOT = folder
    content_repo.CONTENT_ROOT = folder / "content"
    content_repo.CONTENT_ROOT.mkdir(exist_ok=True)
    db.DB_PATH = folder / "platform.db"
    if not (folder / ".git").exists():
        for command in (
            ["init"],
            ["config", "user.name", "Supercoder"],
            ["config", "user.email", "team@example.invalid"],
        ):
            subprocess.run(
                ["git", "-C", str(folder), *command], check=True, capture_output=True
            )
    db.init_db()
    from src.app import app, mount_web

    mount_web()
    return app


def add_user(name, role="user", password=None):
    if not name.strip() or name.strip() != name or db.get_user_role(name):
        raise ValueError("账号为空、含首尾空格或已存在")
    password = password or getpass(f"为 {name} 设置密码（至少 10 位）: ")
    if len(password) < 10:
        raise ValueError("密码太短")
    salt = secrets.token_hex(16)
    with db._cursor() as c:
        c.execute(
            "INSERT INTO users VALUES(?,?,?,?)",
            (name, salt, db._make_password_hash(password, salt), role),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--workshop", action="store_true")
    mode.add_argument("--add-user")
    args = parser.parse_args()
    folder = ROOT / ".runtime" / ("workshop" if args.workshop else "team")
    os.environ.setdefault("EMBEDDING_CACHE_PATH", str(folder / "vectors.db"))
    for key in ("EMBEDDING_PROVIDER", "SKILL_EMBEDDING_PROVIDER"):
        if args.workshop:
            os.environ[key] = "fake"
        else:
            os.environ.setdefault(key, "fake")
    if args.workshop:
        os.environ.update(
            STAGE_CONSOLIDATION_AUTO="0", WIKISKILL_EVALUATOR="http_bench:evaluate"
        )
        from serve import build

        app = build(folder)
        port = 8031
        print("实训账号 demo，本机登录密码保存在", folder / "demo.password")
    else:
        app = team(folder)
        port = 8030
        if not db.get_user_role("admin"):
            add_user("admin", "admin")
        if args.add_user:
            add_user(args.add_user)
            sys.exit()
    uvicorn.run(app, host="127.0.0.1", port=port)
