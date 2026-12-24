"""Exercise web login, one-time device linking, project scope and MCP in isolation."""

import os
import json
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]
from run import team, add_user

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    root = Path(folder)
    os.environ.update(
        TEAM_PROJECT_IDENTITY_FILE=str(root / "device.json"),
        EMBEDDING_PROVIDER="fake",
        SKILL_EMBEDDING_PROVIDER="fake",
    )
    import server

    client = TestClient(team(root))
    password = secrets.token_hex(16)

    def login(user):
        add_user(user, password=password)
        result = client.post(
            "/auth/login", json=dict(username=user, password=password, label="web")
        )
        return {"Authorization": "Bearer " + result.json()["token"]}

    assert client.get("/projects").status_code == 401
    owner = login("owner")
    peer = login("peer")
    project = client.post(
        "/projects", headers=owner, json=dict(name="Test", owner="peer")
    ).json()["project"]
    pid = project["id"]
    assert project["owner"] == "owner"
    assert client.get("/projects/" + pid, headers=peer).status_code == 403
    assert client.put(
        "/projects/" + pid + "/sharing/members",
        headers=owner,
        json=dict(username="peer", role="member"),
    ).is_success
    assert client.get("/projects/" + pid, headers=peer).is_success
    assert (
        client.get("/projects/" + pid + "/improvements", headers=peer).status_code
        == 403
    )
    pair = client.post("/auth/devices/code", headers=owner, json={}).json()
    device = client.post("/auth/devices/pair", json=pair).json()
    assert client.post("/auth/devices/pair", json=pair).status_code == 401

    def get(url, **kwargs):
        r = client.get(url, headers=kwargs.get("headers"))
        r.ok = r.is_success
        return r

    def post(url, **kwargs):
        r = client.post(url, headers=kwargs.get("headers"), json=kwargs["json"])
        r.ok = r.is_success
        return r

    with (
        patch.object(server, "API", "http://testserver"),
        patch.object(server.requests, "get", get),
        patch.object(server.requests, "post", post),
    ):
        assert "未认证" in server.create_project("招聘", confirmed=True)
        server._save_identity("owner", device["token"], "user")
        assert "owner" in server.whoami()
        assert pid in server.list_projects()
        assert pid in server.select_project(pid)
        assert pid in server.project_context()
        assert "尚未创建" in server.create_project("招聘")
        assert "项目名称" in server.create_project("  ", confirmed=True)
        assert len(client.get("/projects", headers=owner).json()) == 1
        created = json.loads(server.create_project(" 招聘 ", "春季", confirmed=True))
        created_id = created["project_id"]
        path = "/projects/" + created_id
        assert created["owner"] == "owner" and created["name"] == "招聘"
        assert created_id in server.project_context()
        assert (
            client.get(path, headers=owner).json()["project"]["description"] == "春季"
        )
        assert client.get(path + "/sharing", headers=owner).json()["role"] == "owner"
        assert client.get(path, headers=peer).status_code == 403
        assert "同名" in server.create_project("招聘", confirmed=True)
        assert len(client.get("/projects", headers=owner).json()) == 2
        assert created_id in server.select_project(created_id)
        other = peer["Authorization"].removeprefix("Bearer ")
        server._save_identity("peer", other, "user")
        assert "身份已切换" in server.create_project("误创建", confirmed=True)
        assert "peer" in server.whoami()
        assert created_id not in server.list_projects()
        assert "没有选中" in server.project_context()
        assert len(client.get("/projects", headers=peer).json()) == 1
        with patch.object(server, "_load_identity", side_effect=[{"token": other}]):
            separate = json.loads(server.create_project("招聘", confirmed=True))
        assert separate["owner"] == "peer" and separate["project_id"] != created_id
        assert (
            client.get("/projects/" + separate["project_id"], headers=owner).status_code
            == 403
        )
        assert client.post("/auth/logout", headers=peer).is_success
        assert "令牌已失效" in server.create_project("无效", confirmed=True)
        assert not server._SELECTED_PROJECT
        server._save_identity("owner", device["token"], "user")
        assert "owner" in server.whoami()
    assert client.post("/auth/logout", headers=owner).is_success
    assert client.get("/projects", headers=owner).status_code == 401
    print("PASS team + MCP")
