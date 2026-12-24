"""Run against a temporary database, no network or real credentials."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
import db


def check(folder):
    client = TestClient(run.team(folder))
    import llm

    db.init_db()
    for name in ["alice", "bob", "carol"]:
        run.add_user(name, password="local-test-password")
    auth = {
        n: {"Authorization": "Bearer " + db.issue_api_token(n)["token"]}
        for n in ("alice", "bob", "carol")
    }

    def request(path, body=None, u="alice", code=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            headers=auth.get(u, {}),
            json=body,
        )
        assert r.status_code == code, (path, r.status_code, r.text)
        return r.json()

    request("", u="guest", code=401)
    team = "/teams/" + request("/teams", dict(name="研发"))["id"]
    request("/teams", dict(name="质量"), "carol")
    rid = request(
        team.replace("/teams/", "/spaces/") + "/invite", dict(username="bob")
    )["id"]
    request("/requests/" + rid, dict(accept=True), "bob")
    request(team + "/libraries", dict(name="测试"), "bob", 403)
    lib = "/" + request(team + "/libraries", dict(name="规范"))["id"]
    other = "/" + request(team + "/libraries", dict(name="私有"))["id"]
    request(lib + "/items", u="carol", code=403)
    a = request(lib + "/documents", dict(title="规范", body="退款必须幂等"), "bob")[
        "id"
    ]
    b = request(
        lib + "/documents", dict(title="故障复盘", body="退款重复提交导致异常")
    )["id"]
    secret = request(other + "/documents", dict(title="内部", body="退款秘密"))["id"]
    request(lib + "/policy", dict(prompt="冲突时注明适用范围"), "bob", 403)
    request(lib + "/policy", dict(prompt="冲突时注明适用范围"))
    topic = dict(title="退款", refs=[a, b])
    excerpt = request(lib + "/extract", topic)["body"]
    assert "[1]" in excerpt and "[2]" in excerpt and "重复提交" in excerpt
    request(lib + "/pages", dict(title="泄漏", refs=[secret], body="test"), code=422)
    fake = llm.FakeLLM("退款需要幂等 [1]，否则会重复提交 [2]。")
    with patch.object(
        llm, "get_llm", return_value=llm.FakeLLM('{"topics":["退款","退款","并发"]}')
    ):
        assert request(lib + "/suggest", dict(refs=[a, b]))["topics"] == [
            "退款",
            "并发",
        ]
        request(lib + "/suggest", dict(refs=[a]), "bob", 403)
    with patch.object(llm, "get_llm", return_value=fake):
        draft = request(lib + "/preview", topic)
        assert "注明适用范围" in fake.calls[0][0]["content"]
        assert "重复提交" in fake.calls[0][1]["content"]
        assert len(request(lib + "/items")["items"]) == 2
    page = request(lib + "/pages", dict(**topic, **draft))["id"]
    request(lib + "/pages", dict(**topic, **draft), code=409)
    request(lib + "/pages", dict(**topic, version=1, body="退款更新"))
    request(lib + "/share", dict(team="质量", enabled=True))
    path = lib + "/read/" + page
    snap = request(path, u="carol")
    request(lib + "/star/" + page, {}, "carol")
    assert request("", u="carol")["stars"][0]["id"] == page
    assert request("", u="bob")["mine"][0]["id"] == a
    assert snap["history"][0]["body"] == draft["body"]
    assert "prompt" not in request(lib + "/items", u="carol")
    request(lib + "/documents", dict(title="污染", body="测试"), "carol", 403)
    found = request("/search?q=退款", u="carol")
    assert {x["id"] for x in found} == {a, b, page}
    request(lib + "/share", dict(team="质量", enabled=False))
    assert not request("", u="carol")["stars"]
    assert not request("/search?q=退款", u="carol")
    request(path, u="carol", code=403)
    request(team + "/member", dict(username="bob", role="remove"))
    request(path, u="bob", code=403)
    print("Team library permissions, maintenance, search and revocation passed")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
