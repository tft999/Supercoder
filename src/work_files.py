"""Private work outputs, separate from indexed knowledge."""

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import Field
from typing import Literal
import db
import library_resources as res
import project_knowledge as pk
import space_model as spaces
from library import User, require, rows

router = APIRouter(prefix="/desk")


class Work(res.Input):
    name: str = Field(min_length=1, max_length=160)
    task: str = Field(default="", max_length=160)
    file: str = Field(default="", max_length=8000000)
    body: str = Field(default="", max_length=500000)
    agent: bool = False
    project_id: str = ""


class Tools(res.Input):
    search: bool
    artifacts: bool


@router.get("/toolbox")
def toolbox(user=User):
    with db._cursor() as c:
        spaces.ensure_personal(c, user, res.DEFAULT_PROMPT)
        return dict(
            clients=rows(
                c,
                "SELECT client,last_seen FROM kb_clients WHERE username=? ORDER BY last_seen DESC",
                user,
            ),
            tools=spaces.tool_flags(c, user),
        )


@router.post("/client")
def check_client(client: Literal["Supercoder MCP"], project_id: str = "", user=User):
    with db._cursor() as c:
        spaces.ensure_personal(c, user, res.DEFAULT_PROMPT)
        c.execute(
            "INSERT OR REPLACE INTO kb_clients VALUES(?,?,?)", (user, client, db._now())
        )
        return dict(user=user, tools=spaces.tool_flags(c, user, project_id))


@router.post("/toolbox/{cid}")
def tools(cid: str, body: Tools, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(
            c.execute(
                "SELECT 1 FROM kb_contexts WHERE username=? AND id=? AND active=1",
                (user, cid),
            ).fetchone(),
            "工作环境已切换，请刷新",
            409,
        )
        c.execute(
            "INSERT OR REPLACE INTO kb_tool_settings VALUES(?,?,?)",
            (cid, body.search, body.artifacts),
        )
        return dict(ok=True)


@router.get("/outputs")
def outputs(user=User):
    with db._cursor() as c:
        return rows(
            c,
            "SELECT id,name,task,version,created,project AS project_id,length(data) AS size FROM work_files WHERE username=? ORDER BY rowid DESC",
            user,
        )


@router.post("/outputs")
def register(body: Work, user=User):
    require(
        "/" not in body.name and "\\" not in body.name and body.name not in (".", ".."),
        "仅填写文件名",
        422,
    )
    require(bool(body.file) != bool(body.body), "请选择一个文件或填写正文", 422)
    data = res.decode(body.file) if body.file else body.body.encode()
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        project = (
            spaces.environment(c, user, body.project_id)["id"]
            if body.project_id or body.agent
            else ""
        )
        if body.agent:
            require(
                spaces.tool_flags(c, user, project)["artifacts"],
                "当前项目未启用成果登记",
            )
        v = c.execute(
            "SELECT coalesce(max(version),0)+1 FROM work_files WHERE username=? AND name=? AND task=? AND project=?",
            (user, body.name, body.task, project),
        ).fetchone()[0]
        key = pk._new_id("output")
        c.execute(
            "INSERT INTO work_files VALUES(?,?,?,?,?,?,?,?)",
            (key, user, body.name, body.task, v, db._now(), data, project),
        )
        return dict(id=key, version=v)


@router.get("/outputs/{key}/file")
def output_file(key: str, preview: bool = False, user=User):
    with db._cursor() as c:
        f = require(
            c.execute(
                "SELECT name,data FROM work_files WHERE id=? AND username=?",
                (key, user),
            ).fetchone(),
            "文件不存在",
            404,
        )
    if preview:
        fmt = f["name"].rsplit(".", 1)[-1].lower()
        return dict(text=res.parse(f["data"], fmt)[:50000])
    return Response(
        f["data"],
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/outputs/{key}/remove")
def remove(key: str, user=User):
    with db._cursor() as c:
        require(
            c.execute(
                "DELETE FROM work_files WHERE username=? AND id=?", (user, key)
            ).rowcount,
            "文件不存在",
            404,
        )
        return dict(ok=True)
