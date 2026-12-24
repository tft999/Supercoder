"""No network. Real SQLite, Git, project APIs and deterministic HTTP checks."""

import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
import restart_chain as chain


def check(base):
    (base / "content").mkdir()
    for args in [
        ("init",),
        ("config", "user.name", "Test"),
        ("config", "user.email", "test@example.invalid"),
    ]:
        subprocess.run(["git", "-C", str(base), *args], check=True, capture_output=True)
    client = chain.boot(base)
    import learning
    import llm
    import db
    import project_knowledge as pk
    from dsh.workshop import http_bench

    pid = client.post("/projects", json={"name": "测试项目", "owner": "alice"}).json()[
        "project"
    ]["id"]
    url = "/projects/" + pid

    def call(path, data=None):
        res = (
            client.get(url + path)
            if data is None
            else client.post(url + path, json=data)
        )
        assert res.is_success, res.text[:400]
        return res.json()

    def start():
        return call(
            "/skill-cycle",
            dict(action="start", title="检查状态码", text="监控请求不跟随跳转"),
        )["id"]

    def finish(tid):
        call(
            "/skill-cycle",
            dict(
                action="finish",
                task_id=tid,
                text='tool-counts:{"shell":1}',
                outcome="success",
                reason="监控返回 302，保留原状态码",
            ),
        )

    old = start()
    assert not call("/learning")["enabled"]
    config = dict(enabled=True, cases=list(http_bench.VALIDATION))
    call("/learning", config)
    live = call("/tasks/" + old + "/record")
    assert live["trace"]["status"] == "collecting" and not live["proposals"]
    finish(old)
    assert not learning.tick()
    # Simulate a completed task from before frozen evidence was introduced.
    with db._cursor() as con:
        con.execute("DELETE FROM task_consolidations WHERE task_id=?", (old,))
    legacy = call("/tasks/" + old + "/record")
    assert legacy["trace"] == call("/tasks/" + old + "/trace")
    assert legacy["trace"]["status"] == "legacy"
    assert not legacy["knowledge"]["revisions"]
    tid = start()
    finish(tid)
    finish(tid)
    # A delivery summary and tool counts do not establish acceptance.
    review = call("/work-review")
    assert review["totals"] == dict(passed=0, failed=0, unverified=2), review
    assert not review["versions"] and not any(review["pairs"].values())
    task = "/tasks/" + tid
    record = call(task + "/record")
    assert record["trace"] == call(task + "/trace")
    assert record["task_status"] == "done"
    assert sorted(i for run in record["runs"] for i in run["event_indexes"]) == [0, 1, 2]
    other = client.post("/projects", json={"name": "隔离项目", "owner": "alice"}).json()["project"]["id"]
    assert client.get("/projects/" + other + task + "/record").status_code in (400, 404)
    assert learning.tick()
    assert call("/learning")["jobs"][0]["state"] == "failed"
    call("/learning/" + tid + "/retry", {})
    wiki = dict(
        op="create",
        title="监控请求检查",
        body="监控时不跟随重定向。",
        source_refs=["R2", "R3"],
        reason="保留状态码",
    )
    skill = dict(
        items=[
            dict(
                title=chain.TITLE,
                body=json.loads(chain.V1),
                pages=["P1"],
                reason="检查跳转",
            )
        ]
    )
    outputs = iter([wiki, skill])
    fake = llm.FakeLLM(lambda *a, **kw: json.dumps(next(outputs)))
    with patch.object(llm, "get_llm", return_value=fake):
        assert learning.tick()
        jobs = call("/learning")["jobs"]
        assert jobs[0]["state"] == "review", jobs
        assert not learning.tick() and not call("/candidates")
        preview = call(task + "/digest")[0]
        pending = call(task + "/record")
        assert pending["proposals"] == [preview]
        assert pending["knowledge"]["learning_state"] == "review"
        assert not pending["knowledge"]["revisions"]
        inbox = client.get("/workspace/inbox").json()
        for field in ("work", "wiki", "shares", "drafts", "suggestions", "candidates", "jobs"):
            assert isinstance(inbox[field], list), field
        assert inbox["wiki"][0]["id"] == preview["id"]
        assert inbox["wiki"][0]["diff"] == preview["preview"]["diff"]
        assert any(t["id"] == tid for t in inbox["work"])
        call(
            task + "/digest/" + preview["id"] + "/decision",
            dict(approve=True, confirmed_by="alice", reason="已核对证据"),
        )
        assert call(task + "/digest")[0]["result"]["review_note"] == "已核对证据"
        assert not client.get("/workspace/inbox").json()["wiki"]
        client = chain.boot(base)
        saved = call(task + "/record")
        assert saved["trace"]["events"] == record["trace"]["events"]
        result = call(task + "/digest")[0]["result"]
        assert saved["knowledge"]["revisions"] == [
            dict(proposal_id=preview["id"], page_id=result["page_id"], revision=result["revision"])
        ]
        assert learning.tick()
        jobs = call("/learning")["jobs"]
        assert len(jobs) == 1 and jobs[0]["state"] == "reports", jobs
        assert not learning.tick()
        assert len(fake.calls) == 2
        assert len(call("/candidates")) == 1
        assert call("/candidates")[0]["trial"]["report"]["eligible"]
        assert client.get("/workspace/inbox").json()["candidates"][0]["eligible"]
        assert not call("/market")["submissions"]
        with db._cursor() as con:
            con.execute(
                "UPDATE learning_jobs SET state='validating' WHERE task_id=?", (tid,)
            )
        assert (
            learning.tick() and len(fake.calls) == 2 and len(call("/candidates")) == 1
        )
        finish(start())
        call("/learning", dict(enabled=False))
        call("/learning", dict(enabled=True, auto_wiki=True))
        assert not learning.tick() and not call("/learning")["jobs"]
        tid = start()
        finish(tid)
        task = "/tasks/" + tid
        outputs = iter([dict(wiki, title="保留原始响应码", body="记录首次响应的状态码。")])
        assert learning.tick()
        entry = call(task + "/digest")[0]
        assert entry["status"] == "applied", entry
        assert "待验证" in entry["result"]["review_note"]
        assert call(task + "/trace")["acceptance"]["status"] == "unverified"
        body = pk.get_wiki_page(entry["result"]["page_id"])["body"]
        assert body.strip() == entry["preview"]["change"]["body"] and body.strip().startswith("> **待验证**"), repr(body)
        assert not client.get("/workspace/inbox").json()["wiki"]
        assert learning.tick() and not learning.tick()
        finish(start())
        outputs = iter([dict(wiki, title="跳转反例", body="此处需要跟随跳转。", evidence_kind="counterexample")])
        assert learning.tick() and call("/learning")["jobs"][0]["state"] == "review"
    print("background learning OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))
