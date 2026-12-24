"""Resource search isolation and local recommendation policy."""

import json
import os

os.environ["DESK_RESOURCE_VECTOR"] = "off"
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]
import run
import db
from harness_knowledge import run as bridge
from device_store import save_device


def check(folder):
    client = TestClient(run.team(folder))
    auth = {}
    for u in ("lead", "dev", "other"):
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

    run.add_user("admin", role="admin", password="offline-test")
    auth["admin"] = db.issue_api_token("admin")["token"]
    url = "/resources/search"

    def search(user, query="", **kw):
        return call(user, url, dict(query=query, **kw))["hits"]

    def approve(result):
        call("admin", "/market/review/" + result["review"], dict(action="approve"))

    team = call("lead", "/spaces", dict(name="工程组"))["id"]
    root = "/spaces/" + team
    lid = call(
        "lead",
        root + "/libraries",
        dict(name="内部库名", options=dict(description="内部流程")),
    )["id"]
    call("lead", "/" + lid + "/documents", dict(title="内部标题", body="私有正文"))
    listing = call(
        "lead",
        "/catalog/publish/" + lid,
        dict(title="对接说明", description="跨项目协作", revision=0),
    )
    assert not search("dev", "对接说明")
    approve(listing)
    row = search("dev", "对接说明")[0]
    assert (
        row["action"] == "apply"
        and lid not in str(row)
        and row["route"].endswith(listing["id"])
    )
    assert not search("dev", "内部") and not search("dev", "私有正文")
    assert search("lead", "内部流程") and not search("lead", "内部流程", scope="market")
    config = dict(
        name="规范",
        description="编码规范",
        phases=["开发"],
        tags=["Python"],
        template="未公开的模板字段",
    )

    def draft(desc):
        return dict(
            kind="prompt",
            content=json.dumps(dict(config, description=desc)),
            submit=True,
        )

    sid = call("lead", "/skills/create/" + team, draft("编码规范"))["id"]
    assert not search("lead", "代码风格")
    action = "/skills/" + sid + "/action"
    call("lead", action, dict(action="publish", revision=1))
    assert not search("dev", "代码风格")
    approve(call("lead", action, dict(action="list", revision=2)))
    assert search("dev", "代码风格")[0]["id"] == sid
    assert not search("dev", "模板字段")
    assert not search("dev", "代码风格", kind="skill")
    assert not search("dev", "天气预报")
    call("lead", "/skills/" + sid + "/draft", dict(draft("团队专享更新"), revision=3))
    call("lead", action, dict(action="publish", revision=4))
    assert not search("dev", "专享更新")
    assert search("lead", "专享更新")[0]["version"] == 2
    assert search("lead", "代码风格", scope="market")[0]["version"] == 1
    cid = call("lead")["contexts"][0]["id"]
    call("dev", url, dict(query="test", project=cid), 403)
    identity = folder / "device.json"
    save_device(
        identity, "http://localhost", dict(username="dev", token=auth["dev"]), False
    )
    sent = []

    def transport(method, address, params, json, headers, **kw):
        if address.endswith(url):
            sent.append(json)
        return client.request(
            method,
            address.removeprefix("http://localhost"),
            params=params,
            json=json,
            headers=headers,
        )

    def local(action, **opts):
        return bridge(
            "http://localhost", identity, str(folder), dict(action=action, **opts)
        )

    with patch("harness_knowledge.requests.request", transport):
        result = local(
            "skills",
            progressive=True,
            discover=True,
            text="帮我检查代码风格，私人笔记不要保存",
        )
        assert result["recommendations"][0]["id"] == sid and not result["loaded"]
        assert sent[-1]["query"] == "代码风格"
        assert not local(
            "skills", progressive=True, discover=True, text="不用推荐代码风格"
        )["recommendations"]
        assert local("resource_detail", id=sid)["hits"][0]["url"].endswith(
            "skills/" + sid
        )
        assert local("resource_search", query="编码规范")["hits"][0]["version"] == 1
        market = local("resource_search", query="市场：代码风格")
        assert market["scope"] == "market" and sent[-1]["scope"] == "market"
        assert market["hits"][0]["id"] == sid
        assert local("resource_recommend", query="市场：编码规范")["hits"][0]["id"] == sid
        detail = local("resource_detail", id="市场：" + sid)["hits"][0]
        assert detail["version"] == 1 and detail["url"].endswith("market/resource/" + sid)
        assert not local("resource_search", query="市场：专享更新")["hits"]
        assert local("resource_search", query="市场：对接说明")["hits"][0]["action"] == "apply"
        call("dev", action, dict(action="enable", version=1, revision=5))
        assert not local("resource_recommend", query="市场：编码规范")["hits"]
        assert not local("resource_recommend", query="编码规范")["hits"]
        call(
            "admin",
            "/market/control/skill/" + sid,
            dict(action="block", revision=5, comment="暂停"),
        )
        assert not local("resource_detail", id=sid)["hits"]
        assert not local("resource_detail", id="市场：" + sid)["hits"]
    print(
        "PASS discovery scope, draft and version isolation, public listings, approval, DSH links, consent, revocation"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
