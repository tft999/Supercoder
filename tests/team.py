"""Exercise web login, one-time device linking, project scope and MCP in isolation."""

import os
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

    with (
        patch.object(server, "API", "http://testserver"),
        patch.object(server.requests, "get", get),
    ):
        server._save_identity("owner", device["token"], "user")
        assert "owner" in server.whoami()
        assert pid in server.list_projects()
        assert pid in server.select_project(pid)
        assert pid in server.project_context()
    assert client.post("/auth/logout", headers=owner).is_success
    assert client.get("/projects", headers=owner).status_code == 401
    print("PASS team + MCP")
