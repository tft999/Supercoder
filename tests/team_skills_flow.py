"""Offline Skill governance and version isolation. No agents or model calls."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
import db


def check(folder):
    client = TestClient(run.team(folder))
    headers = {}
    for u in ("lead", "dev", "viewer", "other"):
        run.add_user(u, password="offline-test")
        headers[u] = {"Authorization": "Bearer " + db.issue_api_token(u)["token"]}

    def call(user, path, body=None, status=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            headers=headers[user],
            json=body,
        )
        assert r.status_code == status, (path, r.status_code, r.text[:120])
        return r.json()

    lead, dev, viewer, other = headers
    run.add_user("reviewer", role="admin", password="offline-test")
    headers["reviewer"] = {
        "Authorization": "Bearer " + db.issue_api_token("reviewer")["token"]
    }

    def approve(result):
        return call(
            "reviewer", "/market/review/" + result["review"], dict(action="approve")
        )

    team = call(lead, "/spaces", {"name": "研发"})["id"]
    for u, role in [(dev, "member"), (viewer, "viewer")]:
        invite = call(lead, f"/spaces/{team}/invite", dict(username=u, role=role))
        call(u, "/requests/" + invite["id"], dict(accept=True))
    create = "/skills/create/" + team
    original = "---\nname: check-build\ndescription: 验证构建结果\n---\n\n对照预期产物检查构建结果。"
    body = dict(content=original)
    call(viewer, create, body, 403)
    call(other, create, body, 403)
    call(dev, create, dict(content="missing frontmatter"), 422)
    call(dev, create, dict(content=original.replace("check-build", "bad/name")), 422)
    for path in ("../bad.md", "scripts/build.py", "assets/../bad.txt"):
        call(dev, create, dict(body, files={path: "example"}), 422)
    sid = call(dev, create, body)["id"]
    call(dev, create, body, 409)
    path = "/skills/" + sid
    team_view = "/skills?team=" + team + "&sid=" + sid
    personal = "/skills?sid=" + sid

    def act(user, op, rev, status=200, **options):
        return call(
            user, path + "/action", dict(action=op, revision=rev, **options), status
        )

    assert not call(dev, "/skills")
    assert not call(lead, "/skills?market=true")
    call(viewer, team_view, status=404)
    call(other, team_view, status=403)
    act(dev, "submit", 1)
    act(dev, "publish", 2, 403)
    act(lead, "reject", 2, 422)
    act(lead, "reject", 2, note="补充失败处理")
    assert "events" not in call(dev, team_view)
    assert call(dev, team_view)["comment"] == "补充失败处理"
    call(dev, path + "/draft", dict(body, revision=3, submit=True))
    act(lead, "publish", 2, 409)
    act(lead, "publish", 4)
    act(lead, "publish", 4, 409)
    call(other, personal, status=404)
    assert call(viewer, team_view)["content"] == original
    pending = act(lead, "list", 5)
    call(other, personal, status=404)
    act(lead, "list", 5, 409)
    call(dev, "/market", status=403)
    call(lead, "/market/review/" + pending["review"], dict(action="approve"), 403)
    approve(pending)
    act(other, "enable", 6, version=1)
    act(dev, "enable", 6, version=1)
    new = original + " 团队内部第二版"
    call(dev, path + "/draft", dict(content=new, revision=6, submit=True))
    call(dev, path + "/draft", dict(body, revision=7), 409)
    assert "团队内部" not in str(call(viewer, team_view))
    assert call(dev, personal)["content"] == original
    act(lead, "publish", 7, note="仅限内部", release="改进检查")
    assert call(dev, personal)["enabled"] == 1
    assert call(dev, personal)["content"] == new
    assert call(other, personal)["content"] == original
    assert "versions" not in call(other, personal)
    act(other, "enable", 8, 403, version=2)
    update = act(lead, "list", 8)
    assert call(other, personal)["version"] == 1
    assert call(other, "/skills/runtime")[0]["version"] == 1
    approve(update)
    assert not call(other, personal)["enabled"]
    assert call(other, personal)["previous"] == 1
    assert "仅限内部" not in str(call(other, personal))
    assert not call(other, "/skills/runtime")
    assert call(dev, "/skills/runtime")[0]["version"] == 1
    assert call(lead, team_view)["distribution"] == [dict(version=1, total=1)]
    act(dev, "scope", 9, 403, project="unavailable", version=1)
    act(dev, "enable", 9, version=2)
    act(lead, "restore", 9, version=1)
    assert (
        call(dev, personal)["version"] == 3
        and call(dev, personal)["content"] == original
    )
    assert call(other, personal)["version"] == 2
    act(lead, "unlist", 10)
    call(other, personal, status=404)
    assert call(dev, personal)["enabled"] == 2
    call(lead, f"/spaces/{team}/member", dict(username=dev, role="remove"))
    call(dev, personal, status=404)
    assert not call(dev, "/skills")
    act(viewer, "enable", 11, version=3)
    act(lead, "retire", 11)
    call(viewer, personal, status=404)
    act(lead, "restore", 12, version=1)
    assert not call(viewer, personal)["enabled"]
    assert len(call(lead, team_view)["versions"]) == 4
    act(viewer, "assign", 13, 403, maintainer=viewer)
    act(lead, "assign", 13, 403, maintainer=viewer)
    act(lead, "assign", 13, maintainer=lead)
    call(lead, path + "/draft", dict(body, revision=14, summary="试验"))
    act(lead, "discard", 15)
    assert call(lead, team_view)["state"] == "idle"
    pending = act(lead, "list", 16)
    url = "/market/review/" + pending["review"]
    call(viewer, url, status=403)
    call("reviewer", url, dict(action="reject"), 422)
    call("reviewer", url, dict(action="reject", comment="补充使用场景"))
    assert call(lead, team_view)["review"]["comment"] == "补充使用场景"
    call("reviewer", url, dict(action="approve"), 409)
    pending = act(lead, "list", 16)
    act(lead, "restore", 16, version=2)
    call("reviewer", "/market/review/" + pending["review"], dict(action="approve"), 409)
    approve(act(lead, "list", 17))
    act(viewer, "enable", 18, version=5)
    act(other, "enable", 18, version=5)
    control = "/market/control/skill/" + sid
    block = dict(action="block", revision=18, comment="暂停使用")
    call(lead, control, block, 403)
    call("reviewer", control, block)
    assert not call(other, "/skills/runtime") and not call(viewer, "/skills/runtime")
    act(lead, "list", 19, 409)
    act(viewer, "enable", 19, 409, version=5)
    call("reviewer", control, dict(block, action="unlock", revision=19))
    assert not call(viewer, personal)["enabled"]
    assert not call(other, "/skills?market=true")
    assert client.get("/desk/skills").status_code == 401
    print(
        "PASS drafts, roles, review, revision conflicts, release history, pins, market, withdrawal and restore"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
