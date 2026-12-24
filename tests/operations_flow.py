"""Local acceptance of feedback, enterprise controls, quotas and recovery."""

import sys
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
import db
import desk_admin
import knowledge_cloud as cloud
from restore_desk import restore


def check(root):
    client = TestClient(run.team(root / "team"))
    headers = {}
    for u in ("boss", "lead", "dev", "outside"):
        run.add_user(u, "admin" if u == "boss" else "user", "test-password")
        headers[u] = {"Authorization": "Bearer " + db.issue_api_token(u)["token"]}

    def call(u, path, body=None, status=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            json=body,
            headers=headers[u],
        )
        assert r.status_code == status, (path, r.status_code, r.text[:130])
        return r.json()

    team = call("lead", "/spaces", dict(name="研发"))["id"]
    invite = call("lead", f"/spaces/{team}/invite", dict(username="dev"))["id"]
    call("dev", "/requests/" + invite, dict(accept=True))
    lid = call("lead", f"/spaces/{team}/libraries", dict(name="规范"))["id"]
    doc = call(
        "lead", f"/{lid}/documents", dict(title="规则", body="每次提交保留记录")
    )["id"]
    page = dict(title="提交", refs=[doc], body="应留记录[1]")
    wiki = call("lead", f"/{lid}/pages", page)["id"]
    call("lead", f"/{lid}/revise/{doc}", dict(version=1, body="保留记录两天"))
    health = "/quality/health/" + lid
    assert call("lead", health)["stale"]
    call("outside", health, status=403)
    body = dict(
        kind="wiki", resource=wiki, version=1, category="error", note="缺少时长"
    )
    call("outside", "/quality", body, 403)
    key = call("dev", "/quality", body)["id"]
    url = "/quality/ticket/" + key
    assert call("lead", "")["feedback_pending"] == 1 and not call("outside", "/quality")
    call("lead", f"/{lid}/pages", dict(page, body="保留记录两天[1]", version=1))
    assert not call("lead", health)["stale"]
    call("dev", url, dict(action="resolve", revision=1, note="测试"), 403)
    call("lead", url, dict(action="resolve", revision=1, note="已修订 v2"))
    call("dev", url, dict(action="reopen", revision=2, note="还需说明例外"))
    call("lead", url, dict(action="resolve", revision=1, note="重复"), 409)
    call("lead", url, dict(action="resolve", revision=3, note="没有例外"))
    call("dev", url, dict(action="confirm", revision=4))
    assert call("dev", "/quality")[0]["state"] == "closed"
    call("lead", "/admin", status=403)
    call("boss", "/admin/create", dict(username="staff", password="test-password"))
    call("boss", "/admin/limits", dict(cap=1, off=False))
    with (
        patch.object(cloud, "credential", return_value="test"),
        patch.object(cloud.requests, "post") as post,
    ):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"usage": {"total_tokens": 40}}
        cloud.request("embeddings", dict(model="test"))
        try:
            cloud.request("embeddings", dict(model="test"))
        except cloud.CloudError:
            pass
        else:
            raise AssertionError("quota")
        assert post.call_count == 1
    assert call("boss", "/admin")["usage"][0]["tokens"] == 40
    op = dict(username="lead", action="disable", reason="离岗")
    call("boss", "/admin/account", op, 409)
    call("boss", "/admin/account", dict(op, transfer={team: "dev"}))
    call("lead", "", status=401)
    assert not db.verify_user_password("lead", "test-password")
    assert any(
        t["id"] == team and t["owner"] == "dev" for t in call("dev", "")["spaces"]
    )
    call("boss", "/admin/account", dict(op, action="restore"))
    call("lead", "", status=401)
    name = call("boss", "/admin/backup", {})["name"]
    restore(desk_admin.folder() / name, root / "recovered")
    with closing(sqlite3.connect(root / "recovered" / "platform.db")) as c:
        assert not c.execute("SELECT 1 FROM api_tokens WHERE revoked=0").fetchone()
        assert (
            c.execute("SELECT state FROM desk_feedback WHERE id=?", (key,)).fetchone()[
                0
            ]
            == "closed"
        )
    print(
        "PASS health, feedback, reopen, permissions, limits, handover, backup and recovery"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
