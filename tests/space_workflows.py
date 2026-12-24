"""End-to-end space roles, migration, contextual retrieval and isolation."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
import db


def check(root):
    app = run.team(root)
    users = ["alice", "bob", "carol", "dan"]
    clients = {}
    for u in users:
        run.add_user(u, password="isolated-account")
        clients[u] = TestClient(
            app, headers={"Authorization": "Bearer " + db.issue_api_token(u)["token"]}
        )

    def call(user, url="", body=None, code=200):
        r = clients[user].request(
            "GET" if body is None else "POST", "/desk" + url, json=body
        )
        assert r.status_code == code, (user, url, r.status_code, r.text[:300])
        return r.json()

    # Synthetic pre-upgrade rows with two leads and an existing read-only grant.
    with db._cursor() as c:
        c.executemany(
            "INSERT INTO kb_teams VALUES(?,?)", [("a", "开发"), ("b", "测试")]
        )
        c.executemany(
            "INSERT INTO kb_members VALUES(?,?,?)",
            [("a", "alice", "lead"), ("a", "bob", "lead"), ("b", "carol", "lead")],
        )
        c.execute("INSERT INTO kb_libraries VALUES('old','a','规范','提示词')")
        c.execute("INSERT INTO kb_grants VALUES('old','b')")
    db.init_db()
    db.init_db()
    first = call("alice")
    assert first["spaces"][1]["owner"] == "alice"
    assert call("bob")["spaces"][1]["role"] == "lead"
    assert call("carol", "/old/items")["role"] == "reader"
    assert len(call("alice")["spaces"]) == 2
    priv = first["contexts"][0]["libraries"][0]
    private = "/" + priv
    pid = first["spaces"][0]["id"]
    call("bob", private + "/items", code=403)
    call("alice", private + "/share", {"team": "测试", "enabled": True}, 403)
    call("alice", "/spaces/" + pid + "/invite", {"username": "bob"}, 404)
    call("dan", "/spaces/" + pid + "/apply", {}, 404)
    call("bob", "/spaces/a/member", {"username": "alice", "role": "remove"}, 409)
    call("bob", "/spaces/a/transfer", {"username": "bob"}, 403)
    invite = (
        "/requests/"
        + call("carol", "/spaces/b/invite", dict(username="dan", role="viewer"))["id"]
    )
    call("carol", invite, dict(accept=True), 403)
    call("bob", invite, dict(accept=True), 403)
    call("dan", invite, dict(accept=True))
    call("dan", invite, dict(accept=True), 409)
    call(
        "alice", "/old/share", dict(team="测试", permission="contribute", enabled=True)
    )
    call("dan", "/old/documents", dict(title="访客", body="拒绝"), 403)
    call("carol", "/old/documents", dict(title="反馈", body="来自测试空间"))
    call("carol", "/old/policy", dict(prompt="覆盖"), 403)
    call("carol", "/old/share", dict(team="开发", enabled=True), 403)
    doc = call(
        "alice", private + "/documents", dict(title="经验", body="事务回滚要求")
    )["id"]
    target = call("alice", private + "/contribute/" + doc, dict(library="old"))["id"]
    assert call("carol", "/old/read/" + target)["body"] == "事务回滚要求"
    call("carol", private + "/read/" + doc, code=403)
    call("alice", private + "/contribute/" + doc, dict(library="old"), 409)
    assert not call("carol", "/search?q=回滚&active=true")
    assert len(call("alice", "/search?q=回滚")) == 2
    assert len(call("alice", "/search?q=回滚&active=true")) == 1
    call("carol", "/contexts", dict(name="越权", libraries=[priv]), 403)
    cid = call("carol", "/contexts", dict(name="支付", libraries=["old"]))["id"]
    call("alice", "/contexts/" + cid + "/activate", {}, 403)
    call("carol", "/contexts/" + cid + "/delete", {}, 409)
    assert len(call("carol", "/search?q=回滚&active=true")) == 1
    assert call("carol", "/old/read/" + target + "?active=true")["title"] == "经验"
    call("alice", "/old/read/" + target + "?active=true", code=403)
    call("alice", "/search?q=回滚&active=true&lid=old", code=403)
    call("alice", "/old/share", dict(team="测试", enabled=False))
    assert not call("carol", "/context")["books"]
    call("alice", "/old/share", dict(team="测试", enabled=True))
    assert not call("carol", "/context")["books"]
    req = "/requests/" + call("dan", "/spaces/a/apply", {})["id"]
    call("dan", req, dict(accept=True), 403)
    call("alice", req, dict(accept=True))
    call("alice", "/spaces/a/transfer", dict(username="dan"))
    call("alice", "/old/policy", dict(prompt="不再授权"), 403)
    call("dan", "/old/policy", dict(prompt="新要求"))
    call("alice", "/spaces/a/member", dict(username="alice", role="remove"))
    call("alice", "/old/items", code=403)
    assert call("dan", "/old/read/" + target)["body"] == "事务回滚要求"
    assert call("alice", private + "/read/" + doc)["title"] == "经验"
    assert not call("alice", "/contexts", dict(name="空环境", libraries=[])).get(
        "error"
    )
    assert not call("alice", "/search?q=回滚&active=true")
    call("alice", "/contexts/" + first["contexts"][0]["id"] + "/activate", {})
    assert call("alice", "/context")["books"][0]["id"] == priv
    print(
        "PASS migration, privacy, invitation, application, transfer, contribution, grants and context isolation"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
