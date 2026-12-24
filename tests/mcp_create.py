"""Exercise the MCP process and HTTP server against a disposable team database."""

import asyncio
import json
import os
from pathlib import Path
import socket
import sys
import tempfile

import mcp
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]


async def check(folder):
    from run import team, add_user, db
    from device_store import save_device

    os.environ.update(EMBEDDING_PROVIDER="fake", LLM_PROVIDER="none")
    app = team(folder)
    add_user("alice", password="isolated-test")
    token = db.issue_api_token("alice")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    url = "http://127.0.0.1:" + str(sock.getsockname()[1])
    identity = folder / "identity.json"
    save_device(identity, url, dict(username="alice", token=token["token"]), False)
    http = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    running = asyncio.create_task(http.serve(sockets=[sock]))
    try:
        while not http.started:
            if running.done():
                await running
                raise RuntimeError("test server failed to start")
            await asyncio.sleep(0.05)
        spec = mcp.StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / "mcp_server/server.py")],
            env=dict(
                SUPERCODER_API=url,
                TEAM_PROJECT_IDENTITY_FILE=str(identity),
                PYTHONUTF8="1",
            ),
        )
        knowledge = {
            "library_workspace", "library_context", "library_check_connection",
            "library_read", "library_search", "artifact_register",
        }
        native = mcp.StdioServerParameters(
            command=spec.command,
            args=spec.args,
            env={**spec.env, "SUPERCODER_NATIVE_KNOWLEDGE": "1"},
        )
        async with (
            mcp.stdio_client(native) as streams,
            mcp.ClientSession(*streams) as session,
        ):
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert knowledge.isdisjoint(names)
            assert {"workspace_flow", "create_project"} <= names
        async with (
            mcp.stdio_client(spec) as streams,
            mcp.ClientSession(*streams) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert knowledge <= {t.name for t in tools}
            tool = next(t for t in tools if t.name == "create_project")
            assert set(tool.input_schema["properties"]) == {
                "name",
                "description",
                "confirmed",
            }

            async def call(tool_name, **args):
                result = await session.call_tool(tool_name, args)
                return result.content[0].text

            assert "alice" in await call("whoami")
            assert "暂无" in await call("list_projects")
            assert "尚未创建" in await call("create_project", name="春招")
            data = json.loads(await call("create_project", name="春招", confirmed=True))
            assert data["owner"] == "alice"
            assert data["project_id"] in await call("project_context")
            assert "同名" in await call("create_project", name="春招", confirmed=True)
            assert (await call("list_projects")).count("春招") == 1

            async def flow(action, folder="a", turn="b", **kw):
                return json.loads(
                    await call(
                        "workspace_flow",
                        workspace=folder * 64,
                        session=turn * 64,
                        data=json.dumps(dict(action=action, **kw)),
                    )
                )

            pid = data["project_id"]
            assert (await flow("open"))["state"] == "choose"
            assert (await flow("bind", project_id=pid))["state"] == "error"
            assert (await flow("bind", project_id=pid, confirmed=True))[
                "state"
            ] == "ready"
            assert (await flow("open", folder="f"))["state"] == "choose"
            assert (await flow("open", turn="c"))["project_id"] == pid
            task = await flow("begin", title="统计面试人数")
            assert task["state"] == "working" and not task["skills"], task
            tid = task["task_id"]
            assert (await flow("begin", title="统计面试人数"))["task_id"] == tid
            assert (await flow("pause", task_id=tid))["state"] == "paused"
            prior = (await flow("open", turn="c"))["unfinished"][0]
            assert prior["id"] == tid and prior["paused"]
            assert (await flow("resume", turn="c", task_id=tid))["task_id"] == tid
            assert (await flow("deliver", task_id=tid, summary="旧会话"))[
                "state"
            ] == "error"
            assert (await flow("deliver", turn="c", task_id=tid, summary="人数已核对"))[
                "state"
            ] == "delivered"
            assert not (await flow("open"))["unfinished"]
            assert (await flow("resume", task_id=tid))["state"] == "error"
            second = await flow("create", name="秋招", confirmed=True)
            assert second["project_id"] != pid
            assert (await flow("open"))["state"] == "choose"
            assert (await flow("open", title="春招录用函"))["project_id"] == pid
            assert (await flow("open", title="春招与秋招对比"))["state"] == "choose"
            assert (await flow("unbind", project_id=pid, confirmed=True))[
                "state"
            ] == "unbound"
            assert (await flow("open"))["project_id"] == second["project_id"]
            before = await flow("begin", title="检查授权前的任务")
            assert (await flow("learning", mode="wiki", confirmed=True))["learning"]
            delivered = await flow(
                "deliver", task_id=before["task_id"], summary="核对完成"
            )
            assert delivered["state"] == "delivered" and not delivered["learning"]
            after = await flow("begin", title="检查授权后的任务")
            assert after["learning"]
            delivered = await flow(
                "deliver", task_id=after["task_id"], summary="核对完成"
            )
            assert delivered["state"] == "delivered" and delivered["learning"]
            assert (await flow("learning", mode="off", confirmed=True))[
                "learning"
            ] is False
            assert db.revoke_api_token(token["id"])
            assert "令牌已失效" in await call(
                "create_project", name="不应创建", confirmed=True
            )
    finally:
        http.should_exit = True
        await running
        sock.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(check(Path(d)))
    print("PASS MCP stdio project creation")
