"""Review conflict handling, evidence scope, archive and reopening."""

import json
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(folder):
    import run
    import db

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

    team = call("lead", "/spaces", dict(name="车载信号"))["id"]
    root = "/spaces/" + team
    req = call("lead", root + "/invite", dict(username="dev", role="member"))
    call("dev", "/requests/" + req["id"], dict(accept=True))
    lib = call("lead", root + "/libraries", dict(name="规范"))["id"]
    repo = "git.example.com/auto/can"
    remote = "git@Git.example.com:auto/can.git"
    call("lead", root + "/recommend", dict(repository=repo, libraries=[lib]))
    url = root + "/ipd"
    profile = dict(
        manager="dev",
        phase="开发",
        status="进行中",
        stack="C++",
        revision=0,
        repositories=[remote, repo],
    )
    call("dev", url, profile, 403)
    call("lead", url, dict(profile, phase="不存在"), 422)
    call("lead", url, dict(profile, finish="2025-01-01", start="2026-01-01"), 422)
    call("lead", url, profile)
    call("lead", url, profile, 409)
    link = root + "/work-environment"
    call("other", link, dict(repository=repo, revision=1), 403)
    call("dev", link, dict(repository="git.example.com/a/b", revision=1), 409)
    assert not any(t.get("ipd") for t in call("other")["spaces"])

    def info():
        return next(t for t in call("dev")["spaces"] if t["id"] == team)["ipd"]

    assert info()["repositories"] == [repo]
    prompt = dict(
        name="测试", description="场景", template="检查", phases=["验证"], tags=[]
    )
    rid = call(
        "lead",
        "/skills/create/" + team,
        dict(kind="prompt", content=json.dumps(prompt), submit=True),
    )["id"]
    call("lead", "/skills/" + rid + "/action", dict(action="publish", revision=1))
    assert not info()["suggestions"]
    endpoint = root + "/review"
    doc = call("lead", "/" + lib + "/documents", dict(title="边界", body="量程"))["id"]
    call("dev", "/quality", dict(kind="doc", resource=doc, version=1, category="used"))
    call("other", endpoint, None, 403)
    cid = call("dev", link, dict(repository=repo, revision=1))["id"]
    d = call("dev", endpoint)
    assert d["editable"] and d["options"][0]["positive"] == 1
    review = dict(
        outcome="通过验证",
        lessons="核对字节序",
        items=[dict(id=doc, version=1), dict(id=rid, version=1)],
    )
    draft = dict(action="save", number=1, revision=1, edit=0, review=review)
    call("dev", endpoint, draft)
    call("lead", endpoint, draft, 409)
    archive = dict(draft, action="archive", edit=1, library=lib)
    call("dev", endpoint, archive, 403)
    call(
        "lead",
        endpoint,
        dict(archive, review=dict(review, items=[dict(id=doc, version=2)])),
        409,
    )
    other = call("lead", "/spaces", dict(name="其他空间"))["id"]
    foreign = call("lead", "/spaces/" + other + "/libraries", dict(name="禁止写入"))[
        "id"
    ]
    external = call(
        "lead", "/" + foreign + "/documents", dict(title="敏感", body="不可引用")
    )["id"]
    call("lead", endpoint, dict(archive, library=foreign), 422)
    call(
        "lead",
        endpoint,
        dict(archive, review=dict(review, items=[dict(id=external, version=1)])),
        409,
    )
    occupied = call("lead", root + "/libraries", dict(name="交付记录"))["id"]
    call(
        "lead",
        "/" + occupied + "/documents",
        dict(title="车载信号 · 项目复盘 #1", body="已有记录"),
    )
    call("lead", endpoint, dict(archive, library=occupied), 409)
    unchanged = call("lead", endpoint)
    assert unchanged["edit"] == 1 and not unchanged["archives"]
    assert unchanged["review"]["outcome"] == "通过验证"
    assert info()["status"] == "进行中"
    assert next(x for x in call("dev")["contexts"] if x["id"] == cid)["ipd"]
    call("lead", endpoint, archive)
    call("lead", endpoint, archive, 409)
    assert info()["status"] == "已归档" and not info()["suggestions"]
    state = call("dev")
    assert not next(x for x in state["contexts"] if x["id"] == cid)["ipd"]
    assert not any(g["team"] == team for g in state["recommendations"])
    call("lead", url, dict(profile, revision=2), 409)
    call("lead", url + "/picks", dict(revision=2, resources=[lib]), 409)
    call("dev", link, dict(repository=repo, revision=2), 403)
    record = call("dev", endpoint)["archives"][0]
    assert len(record["assets"]) == 2
    with db._cursor() as c:
        body = c.execute(
            "SELECT body FROM kb_items WHERE id=?", (record["document"],)
        ).fetchone()[0]
        assert "核对字节序" in body and "量程" not in body
        assert c.execute(
            "SELECT 1 FROM kb_jobs WHERE library=? AND kind='index'", (lib,)
        ).fetchone()
    again = dict(action="reopen", number=2, revision=2, edit=0, reason="补充验证")
    call("dev", endpoint, again, 403)
    call("lead", endpoint, again)
    assert info()["status"] == "进行中"
    call("lead", endpoint, dict(archive, revision=3, edit=0, number=2, library=""))
    records = call("dev", endpoint)["archives"]
    assert records[1] == record and not records[0]["document"]
    print(
        "PASS scoped evidence, concurrent edits, lead archive, indexing, project freeze, reopen and history"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
