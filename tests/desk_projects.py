"""Two stdio clients share one identity while working in different directories."""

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

    os.environ.update(
        EMBEDDING_PROVIDER="fake", LLM_PROVIDER="none", DESK_RESOURCE_VECTOR="off"
    )
    import sqlite3
    import library_resources
    from repository_identity import canonical

    assert canonical("ssh://git@EXAMPLE.org:22/team/pay.git") == "example.org/team/pay"
    assert (
        canonical("https://user:secret@example.org/team/pay.git")
        == "example.org/team/pay"
    )
    for value in (
        "C:/workspace/private/repo",
        "/tmp/projects/foo",
        "file:///tmp/project",
        "../project",
    ):
        try:
            canonical(value)
        except ValueError:
            continue
        raise AssertionError(value)
    dbtest = sqlite3.connect(":memory:")
    dbtest.execute(
        "CREATE TABLE work_files(id TEXT PRIMARY KEY,username TEXT,name TEXT,task TEXT,version INTEGER,created TEXT,data BLOB,UNIQUE(username,name,task,version))"
    )
    dbtest.execute(
        "INSERT INTO work_files VALUES('id','alice','test.md','task',3,'date',?)",
        (b"old",),
    )
    library_resources.migrate(dbtest)
    library_resources.migrate(dbtest)
    assert dbtest.execute("SELECT version,data,project FROM work_files").fetchone() == (
        3,
        b"old",
        "",
    )
    dbtest.close()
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
        import subprocess
        from fastapi.testclient import TestClient

        client = TestClient(app)
        client.headers["Authorization"] = "Bearer " + token["token"]

        def post(path, **data):
            r = client.post("/desk" + path, json=data)
            assert r.is_success, r.text
            return r.json()

        default = client.get("/desk/context").json()
        t = post("/spaces", name="Team")["id"]
        ids = []
        for label in ["payment", "order"]:
            lid = post(f"/spaces/{t}/libraries", name=label)["id"]
            doc = post(f"/{lid}/documents", title=label, body="shared " + label)["id"]
            ids.append((lid, doc))
        dirs = [folder / "payment", folder / "order"]
        for d in dirs:
            d.mkdir()
        subprocess.run(["git", "init", "-q", str(dirs[0])], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(dirs[0]),
                "remote",
                "add",
                "origin",
                "git@example.org:team/pay.git",
            ],
            check=True,
        )
        repo = "example.org/team/pay"
        post(
            f"/spaces/{t}/recommend",
            repository="https://example.org/team/pay.git",
            libraries=[ids[0][0]],
        )

        async def roots(ctx):
            return mcp.types.ListRootsResult(
                roots=[mcp.types.Root(uri=dirs[0].as_uri())]
            )

        async def call(sess, tool, **args):
            r = await sess.call_tool(tool, args)
            text = r.content[0].text
            assert not r.is_error, text
            try:
                return json.loads(text)
            except ValueError:
                return text

        async with (
            mcp.stdio_client(spec) as a,
            mcp.ClientSession(*a, list_roots_callback=roots) as first,
            mcp.stdio_client(spec) as b,
            mcp.ClientSession(*b) as second,
        ):
            await asyncio.gather(first.initialize(), second.initialize())
            info = await call(first, "library_context")
            assert (
                info["state"] == "choose"
                and info["repository"] == repo
                and info["recommendations"]
            ), info
            assert (await call(second, "library_context"))["id"] == default["id"]
            p = await call(
                first,
                "library_workspace",
                action="create",
                name="Pay",
                libraries=[ids[0][0]],
                confirmed=True,
            )
            assert p["state"] == "bound", p
            found = await call(first, "resource_search", query="payment")
            assert found["hits"][0]["id"] == ids[0][0], found
            assert not (await call(first, "resource_recommend", query="payment"))[
                "hits"
            ]
            detail = await call(first, "resource_detail", id=ids[0][0])
            assert detail["hits"][0]["url"].endswith("/doc")
            q = post(
                "/contexts",
                name="Order",
                libraries=[ids[1][0]],
                search=True,
                artifacts=True,
            )
            options = dict(workspace_dir=str(dirs[1]))
            link = await call(
                second,
                "library_workspace",
                action="bind",
                project_id=q["id"],
                confirmed=True,
                **options,
            )
            assert link["id"] == q["id"], link
            post("/contexts/" + default["id"] + "/activate")
            assert (await call(second, "library_context"))["id"] == q["id"]
            assert (await call(second, "library_check_connection"))["tools"][
                "artifacts"
            ]
            assert "请先" in await call(
                second, "library_workspace", action="unbind", **options
            )

            x, y = await asyncio.gather(
                call(first, "library_search", query="shared"),
                call(second, "library_search", query="shared", **options),
            )
            assert [i["title"] for i in x] == ["payment"] and [
                i["title"] for i in y
            ] == ["order"], (x, y)
            assert "未启用" in await call(
                first, "library_read", library_id=ids[1][0], item_id=ids[1][1]
            )
            assert (
                await call(
                    first, "library_read", library_id=ids[0][0], item_id=ids[0][1]
                )
            )["title"] == "payment"
            artifact = dict(name="test.md", body="ok", confirmed=True)
            assert "未启用" in await call(first, "artifact_register", **artifact)
            assert (await call(second, "artifact_register", **options, **artifact))[
                "version"
            ] == 1
            assert client.get("/desk/outputs").json()[0]["project_id"] == q["id"]
            assert (await call(second, "library_context", workspace_dir=str(dirs[0])))[
                "id"
            ] == p["id"]
            assert "多个工作目录" in await call(second, "library_context")
            post("/contexts/" + p["id"] + "/delete")
            assert (await call(first, "library_search", query="shared"))[
                "state"
            ] == "rebind"
            await call(
                second, "library_workspace", action="unbind", confirmed=True, **options
            )
            assert (await call(second, "library_context", **options))[
                "state"
            ] == "choose"
    finally:
        http.should_exit = True
        await running
        sock.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(check(Path(d)))
    print("PASS MCP stdio project isolation")
