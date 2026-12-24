"""Personal defaults, explicit environment choices, revocation and pinned assistants."""

import sys
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def check(folder):
    import run
    import db

    client = TestClient(run.team(folder))
    auth = {}
    for u in ("lead", "member", "external", "admin"):
        run.add_user(
            u, role="admin" if u == "admin" else "user", password="offline-test"
        )
        auth[u] = {"Authorization": "Bearer " + db.issue_api_token(u)["token"]}

    def call(path="", data=None, status=200, u="member"):
        r = client.request(
            "GET" if data is None else "POST",
            "/desk" + path,
            json=data,
            headers=auth[u],
        )
        assert r.status_code == status, (path, r.status_code, r.text[:200])
        return r.json()

    def lead(path, data=None, status=200):
        return call(path, data, status, u="lead")

    team = lead("/spaces", dict(name="研发"))["id"]
    space = "/spaces/" + team

    def invite():
        rid = lead(space + "/invite", dict(username="member", role="member"))["id"]
        call("/requests/" + rid, dict(accept=True))

    invite()
    lib = lead(space + "/libraries", dict(name="规范"))["id"]

    def env(name, u="member"):
        return call(
            "/contexts",
            dict(name=name, libraries=[lib] if u == "member" else [], activate=False),
            u=u,
        )["id"]

    a, b, x = env("甲"), env("乙"), env("外部", "external")

    def url(e):
        return "/environments/" + e + "/resources"

    def resource(e, key, u="member"):
        return next(r for r in call(url(e), u=u)["resources"] if r["id"] == key)

    def change(e, r, mode, version=0, status=200, u="member"):
        return call(
            url(e),
            dict(
                resource_id=r["resource_id"],
                mode=mode,
                version=version,
                expected=r["override"],
                revision=r["revision"],
            ),
            status,
            u,
        )

    def inspect(key):
        rid = resource(a, key)["resource_id"]
        data = call(url(a) + "?inspect_resource=" + rid)
        assert sum("pin_preview" in r for r in data["resources"]) == 1
        return next(r["pin_preview"] for r in data["resources"] if r["id"] == key)

    def versions(e, u="member"):
        return [r["version"] for r in call("/skills/runtime?project=" + e, u=u)]

    def content(n):
        return "---\nname: check-rule\ndescription: 版本检查\n---\n执行版本" + str(n)

    def publish(kind, body):
        key = lead(
            "/skills/create/" + team, dict(kind=kind, content=body, submit=True)
        )["id"]
        lead("/skills/" + key + "/action", dict(action="publish", revision=1))
        return key

    sid = publish("skill", content(1))
    agent = publish(
        "agent",
        json.dumps(
            dict(
                name="校验助手",
                description="审查",
                role="校验员",
                instructions="先核对",
                references=[sid, lib],
                tags=[],
                phases=[],
            )
        ),
    )
    action = "/skills/" + sid + "/action"
    call(action, dict(action="enable", revision=2, version=1, project=a))
    assert versions(a) == [1] and not versions(b)
    assert resource(a, sid)["origin"] == "scoped"
    assert any(r["id"] == sid and r["project"] == a for r in call()["active_skills"])
    assert not any(r["id"] == sid for r in call()["effective_skills"])
    call(url(a), status=403, u="external")
    change(x, resource(a, sid), "pin", 1, 404, u="external")
    change(a, resource(a, agent), "pin", 1)
    call("/assistants/default", dict(project=a, agent=agent, version=1))

    def assistant():
        return call("/assistants/runtime", dict(project=a))

    assert assistant()["active"]["version"] == 1
    assert call(url(a))["knowledge"][0]["id"] == lib
    assert [d["status"] for d in inspect(agent)["dependencies"]] == ["ready", "ready"]
    old = resource(a, sid)
    change(a, old, "off")
    change(a, old, "pin", 1, 409)
    assert inspect(agent)["dependencies"][0] == {"status": "conflict"}
    assert not versions(a) and assistant()["unavailable"]
    assert (
        call("/resources/search", dict(resource=agent, project=a))["hits"][0]["action"]
        == "review"
    )
    call("/assistants/runtime", dict(project=a, component=sid), 403)
    change(a, resource(a, sid), "inherit")
    assert assistant()["active"]
    call(action, dict(action="scope", revision=2, version=1, project=""))
    assert versions(b) == [1]
    change(a, resource(a, sid), "pin", 1)
    lead(
        "/skills/" + sid + "/draft",
        dict(kind="skill", revision=2, content=content(2), submit=True),
    )
    lead(action, dict(action="publish", revision=3))
    change(b, old, "pin", 1, 409)
    change(b, resource(b, sid), "pin", 2)
    assert versions(a) == [1] and versions(b) == [2]
    assert call("/skills/runtime")[0]["version"] == 1
    assert (
        call("/resources/search", dict(resource=sid, project=b))["hits"][0]["action"]
        == "enabled"
    )
    assert (
        call("/resources/search", dict(resource=sid, project=a))["hits"][0]["action"]
        == "review"
    )
    db.init_db()
    assert versions(a) == [1] and versions(b) == [2]
    assert inspect(sid)["affected"] == ["校验助手"]
    change(a, resource(a, sid), "pin", 2)
    assert assistant()["unavailable"] and resource(a, agent)["status"] == "unavailable"
    change(a, resource(a, sid), "inherit")
    assert assistant()["active"]
    change(b, resource(b, sid), "off")
    assert not versions(b) and versions(a) == [1]
    change(b, resource(b, sid), "inherit")
    assert versions(b) == [1]

    def approve(revision):
        review = lead(action, dict(action="list", revision=revision))["review"]
        call("/market/review/" + review, dict(action="approve"), u="admin")

    approve(4)
    target = call("/spaces", dict(name="复用团队"), u="external")["id"]
    settings = "/assistants/space/" + target
    call(settings, dict(action="reference", resource=sid, version=2), u="external")
    assert not versions(x, "external")
    change(x, resource(x, sid, "external"), "pin", 1, 403, "external")
    change(x, resource(x, sid, "external"), "pin", 2, u="external")
    assert versions(x, "external") == [2]
    lead(action, dict(action="unlist", revision=5))
    assert not versions(x, "external") and versions(a) == [1]
    assert not call(settings, u="external")["options"]
    approve(6)
    assert not versions(x, "external")
    lead(action, dict(action="unlist", revision=7))
    change(a, resource(a, sid), "pin", 1)
    call(action, dict(action="disable", revision=8), 409)
    assert versions(a) == [1]
    call(action, dict(action="disable", revision=8, expected_pins={a: 1}))
    assert not versions(a) and not versions(b)
    change(a, resource(a, sid), "pin", 2)
    lead(space + "/member", dict(username="member", role="remove"))
    assert not versions(a) and not call(url(a))["knowledge"]
    invite()
    assert not versions(a) and not assistant()["active"]
    with db._cursor() as c:
        c.execute("DELETE FROM assistant_pins WHERE agent=?", (agent,))
    db.init_db()
    with db._cursor() as c:
        assert not c.execute(
            "SELECT * FROM assistant_pins WHERE agent=?", (agent,)
        ).fetchall()
    call("/contexts/" + a + "/delete", {})
    with db._cursor() as c:
        assert not c.execute(
            "SELECT * FROM environment_choices WHERE context=?", (a,)
        ).fetchall()
    print(
        "PASS scoped defaults, override isolation, pin conflict, stale writes, references, revocation and restart"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
