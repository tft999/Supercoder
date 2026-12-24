"""Per-request project resolution. Directory fingerprints never leave this machine."""

import hashlib
import json
import os
from pathlib import Path
import sqlite3
from contextlib import closing
import subprocess
import sys
from urllib.parse import urlsplit
from urllib.request import url2pathname
import anyio
from weakref import WeakKeyDictionary

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from repository_identity import canonical


# A client without roots may supply the directory on the initial request only.
# Never guess when one transport multiplexes several working directories.
_session_dirs = WeakKeyDictionary()


async def workspace(ctx, explicit):
    # MCP 2.x creates a new ServerSession proxy for each request.
    connection = getattr(ctx.session, "_connection", ctx.session) if ctx else None
    if explicit:
        if ctx:
            old = _session_dirs.get(connection, explicit)
            _session_dirs[connection] = explicit if old == explicit else None
        return explicit
    if ctx and ctx.client_capabilities and ctx.client_capabilities.roots is not None:
        with anyio.fail_after(6):
            roots = (await ctx.session.list_roots()).roots
        if len(roots) > 1:
            raise ValueError("有多个工作目录，请指定当前项目的 workspace_dir")
        if roots:
            uri = urlsplit(str(roots[0].uri))
            if uri.scheme != "file" or uri.netloc not in ("", "localhost"):
                raise ValueError("仅支持本机项目目录")
            return url2pathname(uri.path)
    if ctx and connection in _session_dirs:
        directory = _session_dirs[connection]
        if directory is None:
            raise ValueError("该会话使用过多个工作目录，请指定 workspace_dir")
        return directory
    if os.getenv("SUPERCODER_WORKSPACE"):
        return os.environ["SUPERCODER_WORKSPACE"]
    if (
        Path.cwd() != Path(__file__).resolve().parents[1]
        and (Path.cwd() / ".git").exists()
    ):
        return str(Path.cwd())
    return ""


def identify(directory):
    p = Path(directory)
    if not p.is_absolute() or not p.is_dir():
        raise ValueError("需要有效的本地项目绝对目录")
    p = p.resolve()
    root = next((d for d in (p, *p.parents) if (d / ".git").exists()), None)
    repository = ""
    if root:
        try:
            remote = subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "config",
                    "--local",
                    "--get",
                    "remote.origin.url",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=4,
                encoding="utf-8",
                errors="replace",
                env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            ).stdout
            if not Path(remote.strip()).is_absolute():
                repository = canonical(remote)
        except (ValueError, OSError, subprocess.TimeoutExpired):
            pass
    return os.path.normcase(str(p)), repository


def resolve(
    api, identity, directory, snapshot, action="open", project_id="", confirmed=False
):
    path, repo = identify(directory)
    key = hashlib.sha256(json.dumps([api, snapshot["user"], path]).encode()).hexdigest()
    projects = {p["id"]: p for p in snapshot["projects"]}
    with (
        closing(
            sqlite3.connect(identity.with_name("desk-workspaces.db"), timeout=8)
        ) as db,
        db,
    ):
        db.execute(
            "CREATE TABLE IF NOT EXISTS bindings(scope TEXT PRIMARY KEY,project TEXT,repository TEXT,configured TEXT)"
        )
        link = db.execute(
            "SELECT project,repository,configured FROM bindings WHERE scope=?", (key,)
        ).fetchone()
        if action != "open" and not confirmed:
            raise ValueError("请先向用户确认目录和项目，再使用 confirmed=true")
        if action == "unbind":
            db.execute("DELETE FROM bindings WHERE scope=?", (key,))
            return dict(state="unbound")
        if action == "bind":
            project = projects.get(project_id)
            if not project:
                raise ValueError("项目不存在，请核对账号")
            if project["repository"] and repo != project["repository"]:
                raise ValueError("目录的 Git 仓库与配置不符，请核对项目")
            db.execute(
                "INSERT OR REPLACE INTO bindings VALUES(?,?,?,?)",
                (key, project_id, repo, project["repository"]),
            )
            return dict(state="bound", project_id=project_id, name=project["name"])
        if (
            link
            and link[0] in projects
            and link[1:] == (repo, projects[link[0]]["repository"])
        ):
            return dict(state="bound", project_id=link[0])
        return dict(
            state="rebind" if link else "choose",
            repository=repo,
            account=snapshot["user"],
            projects=[
                dict(
                    id=p["id"],
                    name=p["name"],
                    match=bool(repo and p["repository"] == repo),
                )
                for p in projects.values()
                if not p["repository"] or p["repository"] == repo
            ],
            recommendations=[
                g
                for g in snapshot["recommendations"]
                if repo and g["repository"] == repo
            ],
            libraries=snapshot["libraries"],
            message="请确认关联已有项目，或用 library_workspace 新建。未关联前不使用默认项目。",
        )
