"""Old IPD snapshot -> independent projects; isolate two projects in one space."""

import json
import sys
import subprocess
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(folder):
    import run
    import db

    sys.path.insert(0, str(ROOT / "mcp_server"))
    from harness_knowledge import run as bridge
    from device_store import save_device

    client = TestClient(run.team(folder))
    auth = {}
    for user in ("lead", "dev", "external"):
        run.add_user(user, password="offline-test")
        auth[user] = {"Authorization": "Bearer " + db.issue_api_token(user)["token"]}

    def call(path="", data=None, status=200, user="lead"):
        res = client.request(
            "GET" if data is None else "POST",
            "/desk" + path,
            json=data,
            headers=auth[user],
        )
        assert res.status_code == status, (path, res.status_code, res.text[:180])
        return res.json()

    team = call("/spaces", dict(name="研发"))["id"]
    root = "/spaces/" + team
    other = call("/spaces", dict(name="另一个空间"))["id"]
    req = call(root + "/invite", dict(username="dev", role="member"))
    call("/requests/" + req["id"], dict(accept=True), user="dev")
    lib = call(root + "/libraries", dict(name="交付"))["id"]
    repo = "git.example.com/demo/shared"
    env = call("/contexts", dict(name="旧环境", repository=repo, libraries=[lib]))["id"]
    with db._cursor() as c:
        # Simulate a pre-upgrade database, including a draft and an archived snapshot.
        c.execute("DELETE FROM project_migrations")
        c.execute(
            "INSERT INTO space_ipd VALUES(?,4,1,'开发','进行中','lead','旧目标','','','',?)",
            (team, json.dumps([repo])),
        )
        c.execute(
            "INSERT INTO space_ipd_history VALUES(?,4,'lead','old','开发','进行中','old','调整设置')",
            (team,),
        )
        c.execute("INSERT INTO space_context_link VALUES(?,?)", (env, team))
        c.execute("INSERT INTO space_phase_picks VALUES(?,'开发',?)", (team, lib))
        c.execute(
            "INSERT INTO space_reviews VALUES(?,1,2,'lead','old','{}','old',?)",
            (
                team,
                json.dumps(
                    dict(project=dict(team=team), assets=[], document="", library="")
                ),
            ),
        )
        c.execute(
            "INSERT INTO space_reviews VALUES(?,2,1,'lead','old',?,'','{}')",
            (team, json.dumps(dict(outcome="草稿", lessons="经验", items=[]))),
        )
        c.execute(
            "INSERT INTO projects(id,name,owner,created_at,updated_at) VALUES('old','研发','lead','old','old')"
        )
        c.execute(
            "INSERT INTO space_assistants VALUES(?,'开发','old-agent',3)", (team,)
        )
        c.execute("INSERT INTO space_phase_picks VALUES('missing','开发','bad')")
    try:
        db.init_db()
    except ValueError as e:
        assert "space_phase_picks" in str(e)
    else:
        raise AssertionError("unmapped rows must block migration")
    with db._cursor() as c:
        assert not c.execute("SELECT * FROM managed_projects").fetchall()
        c.execute("DELETE FROM space_phase_picks WHERE team='missing'")
    db.init_db()

    def space():
        return next(t for t in call()["spaces"] if t["id"] == team)

    a = space()["ipd"]["id"]
    db.init_db()
    assert a == space()["ipd"]["id"] and a != team
    assert call("/context?environment_id=" + env)["environment_id"] == env
    call("/context?environment_id=" + env + "&project_id=" + a, status=422)
    call(root + "/projects", status=403, user="external")
    assert call(root + "/projects")["projects"] == space()["projects"]
    with db._cursor() as c:
        assert (
            c.execute(
                "SELECT space_id FROM project_identities WHERE source='historical' AND source_id='old'"
            ).fetchone()[0]
            is None
        )
        assert (
            c.execute(
                "SELECT project_id FROM project_identities WHERE source='ipd' AND source_id=?",
                (team,),
            ).fetchone()[0]
            == a
        )
        assert (
            c.execute(
                "SELECT version FROM managed_assistants WHERE project_id=?", (a,)
            ).fetchone()[0]
            == 3
        )
    assert call(root + "/review")["review"]["outcome"] == "草稿"
    assert space()["ipd"]["history"][0]["revision"] == 4
    cfg = dict(
        name="新项目",
        manager="dev",
        revision=0,
        status="进行中",
        phase="开发",
        repositories=[repo],
    )
    call(root + "/projects", cfg, 403, user="dev")
    b = call(root + "/projects", cfg)["project_id"]
    call(root + "/projects", cfg, 409)
    assert space()["ipd"] is None and len(space()["projects"]) == 2
    call(root + "/review", status=409)
    call(root + "/ipd", dict(cfg, revision=1), 409)
    call(root + "/work-environment", dict(repository=repo, revision=1), 409)
    call(root + "/ipd/picks", dict(revision=1, resources=[]), 409)
    call("/spaces/" + other + "/review?project_id=" + b, status=404)
    call(root + "/review?project_id=" + b, status=403, user="external")
    call(
        "/contexts", dict(name="错误关联", libraries=[], space=other, project_id=b), 404
    )
    assert all(e["name"] != "错误关联" for e in call()["contexts"])
    items = call()["recommendations"]
    assert {g["ipd"]["project_id"] for g in items if g["repository"] == repo} == {a, b}

    def url(path, pid):
        return root + "/" + path + "?project_id=" + pid

    # A legacy client must not associate the first matching project by accident.
    identity = folder / "device.json"
    save_device(
        identity,
        "http://localhost",
        dict(username="dev", token=auth["dev"]["Authorization"].split()[1]),
        False,
    )
    subprocess.run(
        ["git", "-C", str(folder), "remote", "add", "origin", "https://" + repo],
        check=True,
    )

    def transport(method, address, params, json, headers, **kw):
        return client.request(
            method,
            address.removeprefix("http://localhost"),
            params=params,
            json=json,
            headers=headers,
        )

    def local(action, **kw):
        return bridge(
            "http://localhost", identity, str(folder), dict(action=action, **kw)
        )

    with patch("harness_knowledge.requests.request", transport):
        panel = local("panel")
        assert len(panel["matches"]) == 2
        connect = dict(
            mode="connect", confirmed=True, scope=panel["scope"], team=team, revision=1
        )
        try:
            local("apply", **connect)
        except ValueError:
            pass
        else:
            raise AssertionError("ambiguous local binding")
        local("apply", project_id=b, **connect)
        panel = local("panel")
        assert panel["ipd"]["project_id"] == b and not panel["stageResources"]

    second = call(url("work-environment", b), dict(repository=repo, revision=1))["id"]
    assert env != second

    def context(cid):
        return call("/context?project_id=" + cid)["ipd"]

    assert context(env)["project_id"] == a and context(second)["project_id"] == b
    legacy_edit = dict(id=env, name="旧环境", libraries=[lib], space="")
    call("/contexts", legacy_edit, 409)
    assert context(env)["project_id"] == a
    call("/contexts", dict(legacy_edit, project_id=""))
    assert not context(env)
    call("/contexts", dict(legacy_edit, space=team, project_id=a))
    assert context(env)["project_id"] == a
    agent = dict(
        name="项目助手",
        description="检查项目",
        tags=[],
        phases=[],
        role="检查员",
        instructions="检查结论",
        references=[],
    )
    aid = call(
        "/skills/create/" + team,
        dict(kind="agent", content=json.dumps(agent), submit=True),
    )["id"]
    call("/skills/" + aid + "/action", dict(action="publish", revision=1))
    advice = dict(action="recommend", phase="开发", resource=aid, version=1)
    call("/assistants/space/" + team, advice, 409)
    call("/assistants/space/" + team, dict(advice, project_id=b))
    assert not call("/assistants/runtime", dict(project=env))["recommended"]
    assert (
        call("/assistants/runtime", dict(project=second))["recommended"][0]["id"] == aid
    )
    assert not space()["projects"][1]["suggestions"]
    call(url("ipd/picks", b), dict(revision=1, resources=[lib]))
    with patch("harness_knowledge.requests.request", transport):
        assert local("panel")["stageResources"][0]["id"] == lib
    draft = dict(
        action="save",
        revision=2,
        edit=0,
        number=1,
        review=dict(outcome="第二份", lessons="独立"),
    )
    call(url("review", b), draft, user="dev")
    other_state = call(url("review", b))
    assert other_state["archives"] == []
    call(
        url("review", a),
        dict(
            action="archive",
            revision=4,
            number=2,
            edit=1,
            review=dict(outcome="旧成果", lessons="经验"),
            library=lib,
        ),
    )
    assert not context(env) and context(second)["project_id"] == b

    # A new document is visible as space-wide evidence, but not selected in B.
    def saved_state(result):
        return {k: v for k, v in result.items() if k != "options"}

    assert saved_state(call(url("review", b))) == saved_state(other_state)
    assert space()["projects"][1]["suggestions"][0]["id"] == lib
    assert len(call(url("review", a))["archives"]) == 2
    assert (
        call("/assistants/runtime", dict(project=second))["recommended"][0]["id"] == aid
    )
    db.init_db()
    assert not context(env) and saved_state(call(url("review", b))) == saved_state(
        other_state
    )
    assert len(space()["projects"]) == 2
    print(
        "PASS migration rollback, aliases, idempotence, scoped writes, repository overlap, archive isolation"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
