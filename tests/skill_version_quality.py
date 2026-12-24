"""Published Skill feedback and retired space routes, disposable service only."""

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

    team = call("lead", "/spaces", dict(name="版本验收"))["id"]
    root = "/spaces/" + team
    for u, role in [("dev", "member"), ("reader", "viewer")]:
        req = call("lead", root + "/invite", dict(username=u, role=role))
        call(u, "/requests/" + req["id"], dict(accept=True))
    return client, auth, call, root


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
    return sid


def check(folder):
    client, auth, call, root = setup(folder)
    import db

    legacy = folder / "platform.evolution.sqlite"
    assert not legacy.exists()
    assert "space_evolution" not in call("lead")
    assert not any(
        "/spaces/" in path and "/evolution" in path
        for path in client.app.openapi()["paths"]
    )
    assert not legacy.exists()
    legacy.write_bytes(b"untouched legacy store")
    before = legacy.stat().st_mtime_ns
    db.init_db()
    for method in ("GET", "POST"):
        response = client.request(
            method,
            "/desk" + root + "/evolution",
            headers={"Authorization": "Bearer " + auth["lead"]},
        )
        assert response.status_code in (404, 405), response.status_code
    sid = releases(call, root)
    detail = "/skills?team=" + root.split("/")[-1] + "&sid=" + sid

    def verify(user, manage):
        data = call(user, detail)
        assert "私有反馈内容" not in str(data)
        assert {v["version"]: v["feedback"] for v in data["versions"]} == {
            1: {"error": 1} if manage else {},
            2: {"helpful": 1},
        }

    verify("lead", True)
    verify("dev", False)
    verify("reader", False)
    call("other", "/skills?sid=" + sid, status=404)
    call(
        "lead",
        "/skills/" + sid + "/action",
        dict(action="assign", revision=4, maintainer="dev"),
    )
    verify("dev", True)
    assert legacy.read_bytes() == b"untouched legacy store"
    assert legacy.stat().st_mtime_ns == before
    assert list(folder.glob("*.evolution.sqlite*")) == [legacy]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
    print("Skill version feedback, permissions and legacy isolation passed")
