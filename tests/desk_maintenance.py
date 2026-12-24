"""Offline integration checks for the library worker and retrieval API."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run, db


def check(tmp):
    client = TestClient(run.team(tmp))
    import library_maintenance as jobs
    import knowledge_cloud as cloud

    for name in ("owner", "reader"):
        run.add_user(name, password="desk-test-pass")
    tokens = {u: db.issue_api_token(u)["token"] for u in ("owner", "reader")}

    def call(path, data=None, user="owner", code=200):
        r = client.request(
            "POST" if data is not None else "GET",
            "/desk" + path,
            json=data,
            headers={"Authorization": "Bearer " + tokens[user]},
        )
        assert r.status_code == code, (r.status_code, r.text[:200])
        return r.json()

    t = call("/spaces", dict(name="研发"))["id"]
    req = call("/spaces/" + t + "/invite", dict(username="reader", role="viewer"))
    call("/requests/" + req["id"], dict(accept=True), "reader")
    setup = dict(
        name="退款",
        options=dict(
            automation="review",
            strategy="hybrid",
            embedding_model="BAAI/bge-m3",
            rerank=True,
        ),
    )
    lid = call("/spaces/" + t + "/libraries", setup)["id"]
    root = "/" + lid
    doc = call(
        root + "/documents", dict(title="设计规范", body="首次提交必须携带幂等键")
    )["id"]

    def next_job(kind="wiki"):
        with db._cursor() as c:
            c.execute(
                "UPDATE kb_jobs SET due=0 WHERE library=? AND kind=?", (lid, kind)
            )
        assert jobs.step(kind)

    topic = dict(
        title="退款重试",
        body="沿用原键 [1]",
        evidence=[dict(doc=1, quote="必须携带幂等键")],
        conflict="",
    )
    with patch.object(cloud, "generate", return_value=dict(topics=[topic])) as gen:
        next_job()
        d = call(root + "/activity")["drafts"][0]
        assert not call(root + "/activity", user="reader")["drafts"]
        call(root + "/drafts/" + d["id"], dict(accept=True), "reader", 403)
        call(root + "/revise/" + doc, dict(version=1, body="退款必须携带幂等键"))
        call(root + "/drafts/" + d["id"], dict(accept=True), code=409)
        setup["options"]["automation"] = "auto"
        call(root + "/settings", setup)
        next_job()
        page = next(i for i in call(root + "/items")["items"] if i["kind"] == "wiki")
        assert call(root + "/read/" + page["id"])["evidence"][0]["version"] == 2
        assert not jobs.step("wiki")
        call(
            root + "/revise/" + doc,
            dict(version=2, body="退款必须携带幂等键，原键不变"),
        )
        assert call(root + "/read/" + page["id"])["evidence"][0]["stale"]
        topic["body"] = "原键不变 [1]"
        next_job()
        assert call(root + "/read/" + page["id"])["version"] == 2
        topic["conflict"] = "存在分歧"
        call(root + "/rebuild/wiki", {})
        next_job()
        d = call(root + "/activity")["drafts"][0]
        assert d["reasons"] == ["存在分歧"]
        call(root + "/drafts/" + d["id"], dict(accept=True, body="人工审核结果"))
        topic["conflict"] = ""
        call(root + "/rebuild/wiki", {})
        next_job()
        assert "已有人工维护内容" in call(root + "/activity")["drafts"][0]["reasons"]
        topic["evidence"][0]["quote"] = "不存在的原文"
        call(root + "/rebuild/wiki", {})
        next_job()
        assert any("校验" in j["error"] for j in call(root + "/activity")["jobs"])

        def race(*_):
            call(
                root + "/revise/" + doc, dict(version=3, body="最新规范必须携带幂等键")
            )
            return dict(topics=[topic])

        topic["evidence"][0]["quote"] = "必须携带幂等键"
        gen.side_effect = race
        next_job()
        assert not call(root + "/activity")["drafts"]
    with (
        patch.object(cloud, "vectors") as service,
        patch.object(cloud, "rerank", side_effect=RuntimeError),
    ):
        vec = np.ones(1024, dtype=np.float32) / 32
        service.return_value.embed_documents.side_effect = lambda texts: (
            [vec] * len(texts)
        )
        service.return_value.embed_query.return_value = vec
        next_job("index")
        assert call(root + "/activity")["vectors"] == 2
        data = call("/search?explain=true&q=现金")
        assert data["hits"][0]["similarity"] == 1 and data["warnings"]
        service.return_value.embed_query.side_effect = RuntimeError
        data = call("/search?explain=true&q=最新规范")
        assert data["warnings"] and data["hits"][0]["id"] == doc
        assert not call("/search?active=true&q=最新规范")
    print(
        "PASS Wiki review, source versions, conflict, stale jobs, permissions, semantic retrieval and fallback"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
