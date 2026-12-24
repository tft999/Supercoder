"""IPD permissions, project linking, live stage context and revocation."""

import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]
import run
import db
from harness_knowledge import run as bridge
from device_store import save_device


def check(folder):
    client = TestClient(run.team(folder))
    auth = {}
    for u in ("lead", "dev", "other"):
        run.add_user(u, password="offline-test")
        auth[u] = db.issue_api_token(u)["token"]

    def call(u, path="", body=None, status=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            json=body,
            headers={"Authorization": "Bearer " + auth[u]},
        )
        assert r.status_code == status, (path, r.status_code, r.text[:180])
        return r.json()

    team = call("lead", "/spaces", dict(name="车载信号"))["id"]
    root = "/spaces/" + team
    req = call("lead", root + "/invite", dict(username="dev", role="member"))
    call("dev", "/requests/" + req["id"], dict(accept=True))
    lib = call("lead", root + "/libraries", dict(name="规范"))["id"]
    repo = "git.example.com/auto/can"
    remote = "git@Git.example.com:auto/can.git"
    call("lead", root + "/recommend", dict(repository=repo, libraries=[lib]))
    url = root + "/ipd"
    profile = dict(
        manager="dev",
        phase="开发",
        status="进行中",
        stack="C++",
        revision=0,
        repositories=[remote, repo],
    )
    call("dev", url, profile, 403)
    call("lead", url, dict(profile, phase="不存在"), 422)
    call("lead", url, dict(profile, finish="2025-01-01", start="2026-01-01"), 422)
    call("lead", url, profile)
    call("lead", url, profile, 409)
    link = root + "/work-environment"
    call("other", link, dict(repository=repo, revision=1), 403)
    call("dev", link, dict(repository="git.example.com/a/b", revision=1), 409)
    assert not any(t.get("ipd") for t in call("other")["spaces"])

    def info():
        return next(t for t in call("dev")["spaces"] if t["id"] == team)["ipd"]

    assert info()["repositories"] == [repo]
    prompt = dict(
        name="测试", description="场景", template="检查", phases=["验证"], tags=[]
    )
    rid = call(
        "lead",
        "/skills/create/" + team,
        dict(kind="prompt", content=json.dumps(prompt), submit=True),
    )["id"]
    call("lead", "/skills/" + rid + "/action", dict(action="publish", revision=1))
    assert not info()["suggestions"]
    identity = folder / "device.json"
    save_device(
        identity, "http://localhost", dict(username="dev", token=auth["dev"]), False
    )
    subprocess.run(
        ["git", "-C", str(folder), "remote", "add", "origin", remote], check=True
    )

    def transport(method, address, params, json, headers, **kw):
        return client.request(
            method,
            address.removeprefix("http://localhost"),
            params=params,
            json=json,
            headers=headers,
        )

    def local(action, **opts):
        return bridge(
            "http://localhost", identity, str(folder), dict(action=action, **opts)
        )

    with patch("harness_knowledge.requests.request", transport):
        panel = local("panel")
        assert not panel["ipd"] and panel["matches"][0]["team"] == team
        local(
            "apply",
            mode="connect",
            confirmed=True,
            scope=panel["scope"],
            team=team,
            revision=1,
        )
        p = local("panel")
        assert p["selected"] == [lib] and p["ipd"]["phase"] == "开发"
        cid = call("dev", link, dict(repository=repo, revision=1))["id"]
        assert p["project"] == cid
        update = dict(profile, revision=1, phase="验证")
        call("dev", url, dict(update, stack="Go"), 403)
        call("dev", url, update, 422)
        call("dev", url, dict(update, note="自测通过"))
        assert info()["suggestions"][0]["id"] == rid and len(info()["history"]) == 2
        assert local("skills", progressive=True)["ipd"]["phase"] == "验证"
        assert call("dev", "/context?project_id=" + cid)["ipd"]["phase"] == "验证"
        call("dev", url + "/picks", dict(revision=2, resources=[lib]), 403)
        call("lead", url + "/picks", dict(revision=2, resources=["missing"]), 403)
        call("lead", url + "/picks", dict(revision=2, resources=[lib]))
        assert {r["id"] for r in info()["suggestions"]} == {lib, rid}
        call("lead", root + "/member", dict(username="dev", role="remove"))
        assert local("panel")["ipd"] is None and not local("panel")["selected"]
        call("dev", url, dict(update, revision=3), 403)
    cid = call("lead", link, dict(repository=repo, revision=4))["id"]
    call("lead", url, dict(update, revision=4, enabled=False, manager="lead"))
    assert not call("lead", "/context?project_id=" + cid)["ipd"]
    assert len(call("lead", "/context?project_id=" + cid)["books"]) == 1
    print(
        "PASS IPD settings, roles, stage suggestions, Git linking, DSH refresh, revocation and disable"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
