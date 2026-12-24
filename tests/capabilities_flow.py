"""Declarative capability governance. No agents or model calls."""

import sys
import json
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

    def payload(kind, **fields):
        data = dict(
            name=kind,
            description="CAN 信号处理",
            tags=["DBC"],
            phases=["验证"],
            **fields,
        )
        return dict(
            kind=kind, content=json.dumps(data, ensure_ascii=False), submit=True
        )

    def release(body):
        sid = call(dev, create, body)["id"]
        url = "/skills/" + sid + "/action"
        call(dev, url, dict(action="publish", revision=1), 403)
        call(lead, url, dict(action="publish", revision=1))
        call(other, "/skills?sid=" + sid, status=404)
        review = call(lead, url, dict(action="list", revision=2))
        assert not any(
            i["id"] == sid for i in call(other, "/catalog?unified=true")["resources"]
        )
        approve(review)
        call(dev, url, dict(action="enable", version=1, revision=3))
        return sid

    call(dev, create, payload("prompt", template="{{ invalid }}"), 422)
    call(
        dev,
        create,
        payload("agent", role="测试", instructions="检查", references=["unknown"]),
        403,
    )
    mcp = dict(
        transport="stdio", tools=["read_dbc"], permissions="只读", env=["DBC_ROOT"]
    )
    call(dev, create, payload("mcp", **dict(mcp, env=["KEY=value"])), 422)
    call(dev, create, payload("mcp", **dict(mcp, permissions="token=example")), 422)
    call(dev, create, payload("mcp", **mcp, command="unused"), 422)
    mid = release(payload("mcp", **mcp))
    pid = release(payload("prompt", template="检查 {{module}}"))
    aid = release(
        payload("agent", role="测试", instructions="核对", references=[mid, pid])
    )
    assert {i["id"] for i in call(other, "/skills/references")} == {mid, pid}
    assert not call(dev, "/skills/runtime")
    resources = call(other, "/catalog?unified=true")["resources"]
    assert {i["kind"] for i in resources} == {"prompt", "agent", "mcp"}
    assert all(i["tags"] == "DBC" and "content" not in i for i in resources)
    assert {i["resource_kind"] for i in call("reviewer", "/market")["resources"]} == {
        "prompt",
        "agent",
        "mcp",
    }
    change = payload("prompt", template="内部修订")
    call(dev, "/skills/" + pid + "/draft", dict(change, revision=3))
    call(lead, "/skills/" + pid + "/action", dict(action="publish", revision=4))
    assert "内部修订" not in str(call(other, "/skills?sid=" + pid))
    assert "内部修订" in str(call(dev, "/skills?sid=" + pid))
    call(
        "reviewer",
        "/market/control/skill/" + mid,
        dict(action="block", revision=3, comment="暂停"),
    )
    assert call(other, "/skills?sid=" + aid)["dependencies"][0]["unavailable"]
    call(
        other,
        "/skills/" + aid + "/action",
        dict(action="enable", revision=3, version=1),
        403,
    )
    print(
        "PASS typed resources, two-stage approval, isolation, revocation and runtime exclusions"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
