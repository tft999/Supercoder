"""Desktop space experiment acceptance, disposable service only."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def setup(folder):
    import run
    import db

    client = TestClient(run.team(folder))
    auth = {}
    for u in ("lead", "dev", "reader", "other"):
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

    team = call("lead", "/spaces", dict(name="实验空间"))["id"]
    root = "/spaces/" + team
    for u, role in [("dev", "member"), ("reader", "viewer")]:
        req = call("lead", root + "/invite", dict(username=u, role=role))
        call(u, "/requests/" + req["id"], dict(accept=True))
    return client, auth, call, root + "/evolution"


def releases(call, url):
    content = "---\nname: cache-sync\ndescription: 多节点刷新\n---\n先校验时间戳"
    sid = call(
        "lead",
        "/skills/create/" + url.split("/")[2],
        dict(kind="skill", content=content, submit=True),
    )["id"]
    root = "/skills/" + sid
    call("lead", root + "/action", dict(action="publish", revision=1))
    call(
        "dev",
        "/quality",
        dict(
            kind="skill", resource=sid, version=1, category="error", note="私有反馈内容"
        ),
    )
    call(
        "lead",
        root + "/draft",
        dict(kind="skill", content=content + "再刷新", submit=True, revision=2),
    )
    call("lead", root + "/action", dict(action="publish", revision=3))
    call(
        "dev",
        "/quality",
        dict(kind="skill", resource=sid, version=2, category="helpful"),
    )


def seed():
    import db
    import json
    import task_trace
    import project_knowledge as pk

    pid = pk.create_project("私有项目", "lead")["project"]["id"]
    with db._cursor() as c:
        c.execute(
            "INSERT OR IGNORE INTO share_members VALUES(?, 'lead','owner')", (pid,)
        )
        c.execute("INSERT INTO share_members VALUES(?, 'dev','member')", (pid,))
        c.execute(
            "INSERT INTO learning_settings VALUES(?,'lead','allow','','[]','now')",
            (pid,),
        )
        c.execute(
            "INSERT INTO skill_learning VALUES(?,'lead','skill-consent',0)", (pid,)
        )
        c.execute(
            "INSERT INTO market_skills VALUES ('X','私有技能','v1',?,'live')", (pid,)
        )
        c.execute("INSERT INTO market_versions VALUES ('v1','X',1,'run',1,'now')")
        c.execute(
            "INSERT INTO market_bindings VALUES ('run',?,'v1','lead','now')", (pid,)
        )
        c.execute(
            "INSERT INTO wiki_skill_trials(candidate_id,snapshot) VALUES ('run',?)",
            (json.dumps({"digest": "d"}),),
        )
    tasks = []
    for i, user in enumerate(("lead", "dev", "dev")):
        tid = pk.create_task(pid, "私有任务" + str(i), owner=user)["id"]
        tasks.append(tid)
        for seq, (kind, code) in enumerate(
            [("input", None), ("test", 0), ("input", None), ("test", int(i == 2))]
        ):
            task_trace.append(pid, tid, user, "run", seq, kind, "私有内容", code)
        with db._cursor() as c:
            c.execute("UPDATE project_tasks SET status='done' WHERE id=?", (tid,))
            packet = task_trace.snapshot(
                c,
                c.execute("SELECT * FROM project_tasks WHERE id=?", (tid,)).fetchone(),
            )
            c.execute("INSERT INTO task_skill_pins VALUES (?,'run')", (tid,))
            packet["skill_feedback"] = [
                dict(
                    candidate_id="run",
                    digest="d",
                    tests=[e for e in packet["events"] if e["kind"] == "test"],
                )
            ]
            c.execute(
                "INSERT INTO task_consolidations VALUES(?,'ready',?,'now')",
                (tid, json.dumps(packet)),
            )
            c.execute(
                "INSERT OR IGNORE INTO learning_jobs(task_id,project_id,consent_id,updated_at) VALUES(?,?,'allow','now')",
                (tid, pid),
            )
    return pid, tasks


def check(folder):
    client, auth, call, url = setup(folder)
    import db

    lab = Path(db.DB_PATH).with_suffix(".evolution.sqlite")
    assert not call("lead", url)["atoms"] and not lab.exists()
    call("other", url, None, 403)
    with db._cursor() as c:
        personal = c.execute(
            "SELECT id FROM kb_spaces WHERE kind!='shared' AND owner='lead'"
        ).fetchone()
    if personal:
        call("lead", "/spaces/" + personal[0] + "/evolution", None, 404)
    call("lead", "/spaces/invalid/evolution", None, 404)
    config = dict(revision=0, atoms=False, quality=True)
    for actor in ("dev", "reader"):
        call(actor, url + "/settings", config, 403)
    call("lead", url + "/settings", config)
    call("lead", url + "/settings", config, 409)
    releases(call, url)
    first, second = call("lead", url)["profiles"]
    assert first["version"] == 2 and first["feedback"] == {"helpful": 1}
    assert (
        second["feedback"] == {"error": 1}
        and not call("reader", url)["profiles"][1]["feedback"]
    )
    assert "私有反馈" not in str(second)
    call(
        "lead",
        url + "/settings",
        dict(revision=1, atoms=True, quality=False, destinations=["foreign"]),
        422,
    )
    call("lead", url + "/settings", dict(revision=1, atoms=True, quality=False))
    assert not call("dev", url)["quality"]
    print("PASS space controls")
    pid, tasks = seed()
    assert not call("dev", url)["tasks"]
    grant = dict(project=pid, enabled=True, revision=2)
    call("dev", url + "/sources", grant, 403)
    call("lead", url + "/sources", grant)
    assert len(call("dev", url)["tasks"]) == 2
    assert "tasks" not in call("reader", url)
    call("dev", url + "/tasks/" + tasks[0], None, 404)
    call("reader", url + "/tasks/" + tasks[0], None, 403)
    for i, task in enumerate(tasks):
        actor = "dev" if i else "lead"
        prev = call(actor, url + "/tasks/" + task)
        assert len(prev["segments"]) == 2 and "私有内容" not in str(prev)
        part = dict(
            start=1, end=4, topic="缓存刷新", method="检查失效时间", condition="多节点"
        )
        body = dict(
            task=task, snapshot=prev["snapshot"], revision=3 + i, segments=[part]
        )
        call(actor, url + "/contribute", dict(body, snapshot="old"), 409)
        call(actor, url + "/contribute", dict(body, segments=[part, part]), 422)
        call(
            actor,
            url + "/contribute",
            dict(body, segments=[dict(part, method="token=private")]),
            422,
        )
        call(actor, url + "/contribute", body)
    call("dev", url + "/withdraw", dict(task=tasks[0], revision=6), 403)
    print("PASS source and preview")
    (group,) = call("reader", url)["groups"]
    assert "items" not in group and (
        group["tasks"],
        group["members"],
        group["passed"],
        group["failed"],
    ) == (3, 2, 2, 1)
    key = dict(key=group["key"])
    call("reader", url + "/distill", key, 403)
    report = call("dev", url + "/distill", key)
    assert len(report["lines"]) == 2 and tasks[0] not in str(report)
    assert "私有任务0" not in str(call("dev", url))
    print("PASS scoped distillation")
    call("lead", url + "/settings", dict(revision=6, atoms=True, quality=True))
    state = call("lead", url)
    assert state["groups"][0]["advice"]["action"] == "NOOP"
    market = state["profiles"][-1]
    assert (
        market["source"] == "history" and market["tasks"] == 3 and market["failed"] == 1
    ), market
    assert "私有技能" not in str(market)
    import space_lab
    import lab_analysis as analysis

    with space_lab.session(state["team"], "lead") as (c, view):
        atoms = analysis.evidence(c, view)
        repeat = analysis.groups(atoms + atoms)[0]
        assert repeat["count"] == 6 and repeat["tasks"] == 3
        assert (
            len(analysis.groups(atoms + [dict(atoms[0], destination="different")])) == 2
        )
        assert len(analysis.groups(atoms + [dict(atoms[0], target="another")])) == 2
    with db._cursor() as c:
        c.execute("UPDATE skill_learning SET consent='new' WHERE project_id=?", (pid,))
    assert len(call("lead", url)["profiles"]) == 2
    with db._cursor() as c:
        c.execute(
            "UPDATE skill_learning SET consent='skill-consent' WHERE project_id=?",
            (pid,),
        )
    related = dict(
        target="x",
        passed=2,
        failed=0,
        topic="缓存刷新",
        items=[
            dict(method="逐项刷新", result="passed", condition=k)
            for k in ["单机", "集群"]
        ],
    )
    assert analysis.history_advice(True, 2)["action"] == "FIX"
    assert analysis.history_advice(False, 2)["action"] == "NOOP"
    assert (
        analysis.outcome(
            [dict(kind="test", exit_code=code, check="integration") for code in (1, 0)]
        )
        == "recovered"
    )
    assert analysis.suggest(related, {"x": {}})["action"] == "DERIVED"
    assert analysis.suggest(dict(related, target=""), {})["action"] == "CAPTURED"
    with db._cursor() as c:
        c.execute("INSERT INTO market_revocations VALUES('v1','lead','now')")
    assert len(call("lead", url)["profiles"]) == 2
    print("PASS evidence and skill versions")
    call("lead", url + "/withdraw", dict(task=tasks[0], revision=7))
    call("lead", url + "/distill", key, 409)
    assert call("lead", url)["groups"][0]["tasks"] == 2
    for role in ("viewer", "member"):
        call(
            "lead",
            url.removesuffix("/evolution") + "/member",
            dict(username="dev", role=role),
        )
        assert not call("lead", url)["groups"]
    with db._cursor() as c:
        c.execute("DELETE FROM learning_settings WHERE project_id=?", (pid,))
    assert not call("dev", url)["mine"]
    assert not call("lead", url)["grants"]
    project = call(
        "lead",
        url.removesuffix("/evolution") + "/projects",
        dict(name="适配验证", manager="lead", phase="开发", status="进行中"),
    )["project_id"]
    call(
        "lead",
        url + "/settings",
        dict(revision=8, atoms=True, quality=False, destinations=[project]),
    )
    with db._cursor() as c:
        c.execute(
            "INSERT INTO learning_settings VALUES(?,'lead','allow','','[]','now')",
            (pid,),
        )
    call("lead", url + "/sources", dict(grant, revision=9))
    call("dev", url + "/contribute", dict(body, revision=10, destination=project))
    assert call("reader", url)["groups"][0]["destination"] == project
    call("lead", url + "/settings", dict(revision=11, atoms=True, quality=False))
    assert not call("dev", url)["mine"]
    call("dev", url + "/contribute", dict(body, revision=12))
    from unittest.mock import patch

    with patch("lab_evidence.time", return_value=4000000000):
        assert not call("lead", url)["groups"]
    assert not call("dev", url)["mine"] and not call("lead", url)["grants"]
    call("lead", url + "/sources", dict(grant, revision=13))
    source = call("lead", url)["grants"][0]["key"]
    call("lead", url + "/sources", dict(project=source, enabled=False, revision=14))
    assert not call("dev", url)["tasks"]
    call("lead", url + "/sources", dict(grant, revision=15))
    call("dev", url + "/contribute", dict(body, revision=16))
    call("lead", url + "/settings", dict(revision=17, atoms=False, quality=True))
    assert "groups" not in call("reader", url)
    call("lead", url + "/settings", dict(revision=18, atoms=True, quality=True))
    assert not call("dev", url)["mine"] and not call("lead", url)["grants"]
    print("PASS destination removal, expiration, revocation and opt-out")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
