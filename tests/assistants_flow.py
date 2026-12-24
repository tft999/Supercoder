"""Agent dependency checks, local selection and Wiki policies."""

import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]


def check(folder):
    import run
    import db
    from harness_knowledge import run as bridge
    from device_store import save_device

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
    origin = "git@Git.example.com:auto/can.git"
    call("lead", root + "/recommend", dict(repository=repo, libraries=[lib]))
    url = root + "/ipd"
    profile = dict(
        manager="dev",
        phase="开发",
        status="进行中",
        stack="C++",
        revision=0,
        repositories=[origin, repo],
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
    import library_wiki

    run.add_user("admin", role="admin", password="offline-test")
    auth["admin"] = db.issue_api_token("admin")["token"]
    target = call("other", "/spaces", dict(name="仪表组"))["id"]

    def publish(kind, name, **extra):
        base = dict(name=name, description="审核用途", tags=[], phases=[])
        if kind == "skill":
            content = "---\nname: " + name + "\ndescription: 验证信号\n---\n核对量程"
        else:
            content = json.dumps(dict(base, **extra))
        sid = call(
            "lead",
            "/skills/create/" + team,
            dict(kind=kind, content=content, submit=True),
        )["id"]
        call("lead", "/skills/" + sid + "/action", dict(action="publish", revision=1))
        return sid

    def market(sid):
        r = call("lead", "/skills/" + sid + "/action", dict(action="list", revision=2))
        call("admin", "/market/review/" + r["review"], dict(action="approve"))

    def enable(user, sid, rev=2, status=200, **data):
        call(
            user,
            "/skills/" + sid + "/action",
            dict(action="enable", revision=rev, version=1, **data),
            status,
        )

    skill = publish("skill", "can-check")
    prompt = publish("prompt", "信号模板", template="核对 {{signal}}")
    agent = publish(
        "agent",
        "验证助手",
        role="测试员",
        instructions="先检查原始定义",
        references=[skill, prompt, lib],
    )
    wiki = publish(
        "agent",
        "Wiki 维护",
        runtime="wiki",
        role="维护员",
        instructions="保留字节序",
        references=[],
    )

    def revise(key, status=200, **updates):
        detail = call("lead", "/skills?sid=" + key)
        config = json.loads(detail["content"])
        config.update(updates)
        call(
            "lead",
            "/skills/" + key + "/draft",
            dict(
                kind=detail["kind"], revision=2, submit=True, content=json.dumps(config)
            ),
            status,
        )

    revise(wiki, 422, runtime="harness")
    revise(prompt, template="新版 {{signal}}")
    call("lead", "/skills/" + prompt + "/action", dict(action="publish", revision=3))
    assert call("dev", "/skills?sid=" + agent)["dependencies"][1]["version"] == 1
    settings = "/assistants/space/" + team
    remote = "/assistants/space/" + target
    call("dev", settings, dict(action="wiki", resource=wiki, version=1), 403)
    enable("dev", wiki, status=409)
    call("lead", settings, dict(action="wiki", resource=agent, version=1), 409)
    call(
        "lead",
        settings,
        dict(action="wiki", resource=wiki, version=1, extra="核验精度"),
    )
    with db._cursor() as c:
        system = library_wiki.instructions(c, lib)
        assert "保留字节序" in system and "核验精度" in system
    call(
        "lead",
        settings,
        dict(action="recommend", resource=agent, version=1, phase="开发"),
    )
    ref = dict(action="reference", resource=skill, version=1)
    call("other", remote, ref, 409)
    market(skill)
    call("other", remote, ref)
    assert any(a["external"] for a in call("other", remote)["options"])
    call("other", remote, dict(ref, action="remove"))
    assert not call("other", remote)["options"]
    call("other", remote, ref)
    call(
        "other",
        "/assistants/default",
        dict(project="missing", agent=agent, version=1),
        403,
    )
    identity = folder / "device.json"
    save_device(
        identity, "http://localhost", dict(username="dev", token=auth["dev"]), False
    )
    subprocess.run(
        ["git", "-C", str(folder), "remote", "add", "origin", origin], check=True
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
        current = dict(project=cid, agent=agent, version=1)
        call("dev", "/assistants/default", current, 409)
        enable("dev", agent, project=cid)
        assert not call("dev", "/assistants/runtime", {})["agents"]
        panel = local("panel")
        assert panel["assistants"]["agents"][0]["recommended"] == "开发"
        assert panel["spaceName"] == "车载信号"
        assert panel["directoryProject"] == cid
        assert not panel["environmentOverride"]
        alt = next(x for x in panel["projects"] if x["id"] != cid)
        override = dict(scope=panel["scope"], id=alt["id"])
        switched = local("panel", sessionEnvironment=override)
        assert switched["project"] == alt["id"] and switched["environmentOverride"]
        assert switched["directoryProject"] == cid
        assert not switched["assistants"]["agents"]
        assert local("panel", sessionEnvironment=dict(override,scope="stale"))["environmentExpired"]
        assert local("panel")["project"] == cid
        scope = dict(scope=panel["scope"], confirmed=True, project=cid)
        choice = local("agent_pick", **scope, agent=agent, version=1, persist=False)[
            "selection"
        ]
        assert not local("panel")["assistants"]["active"]
        run1 = local("skills", assistant=choice, progressive=True, text="你好")
        assert run1["assistant"]["instructions"] == "先检查原始定义"
        assert "核对量程" not in str(run1)
        assert local(
            "fetch_skill", assistant=choice, id=skill, version=1, scope=run1["scope"]
        )["content"].endswith("核对量程")
        assert (
            local("fetch_prompt", assistant=choice, id=prompt, scope=run1["scope"])[
                "content"
            ]
            == "核对 {{signal}}"
        )
        try:
            local("fetch_prompt", id=prompt, scope=run1["scope"])
            raise AssertionError("stale scope accepted")
        except ValueError:
            pass
        local("agent_pick", **scope, agent=agent, version=1, persist=True)
        assert local("panel")["assistants"]["active"]["id"] == agent
        # The desktop plugin opts in per session without changing legacy defaults.
        def session(action, **kwargs):
            return local(action, sessionAgentOnly=True, **kwargs)

        assert not session("panel")["assistants"]["active"]
        assert session("panel")["assistants"]["default"] == agent
        assert not session("skills", progressive=True)["assistant"]
        follow = session("agent_pick", **scope, followDefault=True)["selection"]
        assert session("skills", assistant=follow, progressive=True)["assistant"]["id"] == agent
        assert session("skills", assistant=choice, progressive=True)["assistant"]["id"] == agent
        off = session("agent_pick", **scope, agent="", version=0)["selection"]
        assert not session("skills", assistant=off, progressive=True)["assistant"]
        assert not session("skills", assistant=dict(choice,scope="other"), progressive=True)["assistant"]
        assert session("panel")["assistants"]["default"] == agent
        generic = local("agent_pick", **scope, agent="", version=0, persist=False)[
            "selection"
        ]
        assert not local("skills", assistant=generic, progressive=True)["assistant"]
        reset = local("agent_pick", **scope, assistant=generic, followDefault=True)[
            "selection"
        ]
        assert (
            local("skills", assistant=reset, progressive=True)["assistant"]["id"]
            == agent
        )
        call(
            "admin",
            "/market/control/skill/" + skill,
            dict(action="block", revision=3, comment="暂停"),
        )
        assert not call("other", remote)["options"]
        assert local("panel")["assistants"]["unavailable"]
        assert not local("skills", progressive=True)["assistant"]
        call("dev", "/skills/" + agent + "/action", dict(action="disable", revision=3))
        assert not local("panel")["assistants"]["default"]
    print(
        "PASS wiki policy, pinned dependencies, space reference, agent choice, revocation and scopes"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
