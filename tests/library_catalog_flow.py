"""Market discovery, two-stage approval, project access and revoke in a disposable DB."""

from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import os
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
import db


def check(folder):
    os.environ.update(LLM_PROVIDER="none", EMBEDDING_PROVIDER="fake")
    client = TestClient(run.team(folder))
    headers = {}
    for u in ("provider", "team", "staff", "outside"):
        run.add_user(u, password="offline-test")
        headers[u] = {"Authorization": "Bearer " + db.issue_api_token(u)["token"]}

    def call(u, path, data=None, status=200):
        r = client.request(
            "GET" if data is None else "POST",
            "/desk" + path,
            json=data,
            headers=headers[u],
        )
        assert r.status_code == status, (path, r.status_code, r.text[:180])
        return r.json()

    p, t, m, x = headers
    run.add_user("reviewer", role="admin", password="offline-test")
    headers["reviewer"] = {
        "Authorization": "Bearer " + db.issue_api_token("reviewer")["token"]
    }

    def approve(result):
        return call(
            "reviewer", "/market/review/" + result["review"], dict(action="approve")
        )

    def invite():
        key = call(t, f"/spaces/{target}/invite", dict(username=m))["id"]
        call(m, "/requests/" + key, dict(accept=True))

    origin = call(p, "/spaces", dict(name="支付组"))["id"]
    target = call(t, "/spaces", dict(name="订单组"))["id"]
    other = call(x, "/spaces", dict(name="售后组"))["id"]
    invite()
    lid = call(
        p,
        f"/spaces/{origin}/libraries",
        dict(name="内部库名", options=dict(description="内部说明")),
    )["id"]
    doc = call(
        p, f"/{lid}/documents", dict(title="内部标题", body="内部资料 退款5000")
    )["id"]
    listing = dict(title="接入规范", description="供联调使用", revision=0)
    home = call(t, "")
    private = home["books"][0]["id"]
    default = next(c["id"] for c in home["contexts"] if c["active"])
    project = call(
        t, "/contexts", dict(name="订单", libraries=[private], activate=False)
    )["id"]
    call(t, "/catalog/publish/" + private, listing, 403)
    call(t, "/catalog/publish/" + lid, listing, 403)
    pending = call(p, "/catalog/publish/" + lid, listing)
    key = pending["id"]
    assert not call(t, "/catalog")["items"]
    assert "内部" not in str(call("reviewer", "/market"))
    approve(pending)
    base = "/catalog/" + key
    read = f"/{lid}/read/{doc}"
    q = f"/search?project_id={project}&q=退款"
    assert client.get("/desk/catalog").status_code == 401
    market = call(t, "/catalog")
    assert "内部" not in str(market) and lid not in str(market)
    call(t, read, status=403)
    call(t, base + "/attach", dict(project=project), 403)
    assert not call(t, "/search?q=退款")
    ask = dict(target=target, reason="联调", revision=1)
    call(x, base + "/request", ask, 403)
    rid = call(m, base + "/request", ask)["id"]
    call(t, base + "/request", ask, 409)
    assert not call(p, "/catalog")["requests"]

    def act(who, rid, action, status=200):
        return call(who, "/catalog/decide/" + rid, dict(action=action), status)

    act(m, rid, "submit", 403)
    act(t, rid, "submit")
    act(t, rid, "approve", 403)
    act(p, rid, "approve")
    act(p, rid, "approve", 409)
    assert call(m, read)["version"] == 1
    call(t, f"/{lid}/documents", dict(title="test", body="write"), 403)
    call(x, read, status=403)
    call(m, base + "/attach", dict(project=project), 403)
    call(t, base + "/attach", dict(project=project))
    call(t, base + "/attach", dict(project=project))
    projects = call(t, "")["contexts"]
    assert next(c["id"] for c in projects if c["active"]) == default
    assert set(next(c["libraries"] for c in projects if c["id"] == project)) == {
        private,
        lid,
    }
    call(p, f"/{lid}/revise/{doc}", dict(version=1, body="退款3000"))
    assert "3000" in call(t, q)[0]["excerpt"]
    rid = call(x, base + "/request", dict(ask, target=other))["id"]
    call(p, f"/catalog/unpublish/{lid}/1", {})
    assert not call(t, "/catalog")["items"] and call(t, q)
    act(p, rid, "approve", 409)
    call(p, f"/{lid}/share", dict(team="订单组", enabled=False))
    assert not call(t, q)
    call(t, read, status=403)
    approve(call(p, "/catalog/publish/" + lid, dict(listing, revision=2)))
    call(t, base + "/request", ask, 409)
    ask["revision"] = 3
    rid = call(m, base + "/request", ask)["id"]
    call(t, f"/spaces/{target}/member", dict(username=m, role="remove"))
    act(t, rid, "submit", 409)
    rid = call(t, base + "/request", ask)["id"]
    act(p, rid, "reject")
    rid = call(t, base + "/request", ask)["id"]
    act(t, rid, "withdraw")
    rid = call(t, base + "/request", ask)["id"]
    call(p, f"/{lid}/share", dict(team="订单组", enabled=True, permission="contribute"))
    act(p, rid, "approve", 409)
    assert (
        next(b["role"] for b in call(t, "")["books"] if b["id"] == lid) == "contribute"
    )
    assert not call(t, q)
    rev = call(p, "/catalog/manage/" + lid)["revision"]
    update = call(
        p, "/catalog/publish/" + lid, dict(listing, title="新版说明", revision=rev)
    )
    assert call(x, "/catalog")["items"][0]["title"] == "接入规范"
    call(p, "/market/review/" + update["review"], dict(action="withdraw"))
    call("reviewer", "/market/review/" + update["review"], dict(action="approve"), 409)
    control = "/market/control/library/" + lid
    stop = dict(action="remove", revision=rev, comment="重新核对")
    call("reviewer", control, stop)
    assert call(t, read) and not call(x, "/catalog")["items"]
    call("reviewer", control, dict(stop, action="block", revision=rev + 1))
    call(t, read, status=403)
    call(p, read, status=403)
    call("reviewer", control, dict(stop, action="unlock", revision=rev + 2))
    assert call(t, read) and not call(x, "/catalog")["items"]
    # Enterprise admins who also lead a space cannot approve their own request.
    owned = call("reviewer", "/spaces", dict(name="管理员空间"))["id"]
    own = call("reviewer", f"/spaces/{owned}/libraries", dict(name="测试库"))["id"]
    review = call("reviewer", "/catalog/publish/" + own, listing)["review"]
    call("reviewer", "/market/review/" + review, dict(action="approve"), 403)
    print(
        "PASS catalog privacy, approvals, project selection, live updates, unpublish, revoke, regrant"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
