"""Offline end-to-end test. Each stage boots a fresh app against one temporary project."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TITLE = "HTTP 客户端策略"
V1 = '{"monitor":{"follow":false}}'
V2 = '{"monitor":{"follow":false},"article":{"retry":[503]}}'


def boot(base):
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    os.environ.update(
        LLM_PROVIDER="none",
        EMBEDDING_PROVIDER="fake",
        STAGE_CONSOLIDATION_AUTO="0",
        WIKISKILL_EVALUATOR="dsh.workshop.http_bench:evaluate",
    )
    import db, content_repo

    db.DB_PATH = base / "platform.db"
    content_repo.ROOT = base
    content_repo.CONTENT_ROOT = base / "content"
    db.init_db()
    from src.app import app
    from fastapi.testclient import TestClient

    with db._cursor() as cursor:
        cursor.execute(
            "INSERT OR IGNORE INTO users VALUES (?,?,?,?)",
            ("alice", "test", "disabled", "user"),
        )
    client = TestClient(app)
    client.headers["Authorization"] = "Bearer " + db.issue_api_token("alice")["token"]
    return client


def phase(base, stage):
    client = boot(base)
    from dsh.workshop import http_bench as bench

    state = base / "progress.json"
    d = json.loads(state.read_text("utf8")) if state.exists() else {}
    if not d:
        res = client.post("/projects", json=dict(name="HTTP · 通用链路", owner="alice"))
        assert res.status_code == 201, res.text
        d["pid"] = res.json()["project"]["id"]
    url = "/projects/" + d["pid"]

    def call(path, data=None, expected=200):
        r = (
            client.get(url + path)
            if data is None
            else client.post(url + path, json=data)
        )
        assert r.status_code == expected, (path, r.status_code, r.text[:600])
        return r.json()

    def cycle(action, **kw):
        return call("/skill-cycle", dict(action=action, **kw))

    def queue():
        rows = call("/improvements")
        assert len(rows) == len({row["task_id"] for row in rows})
        return {row["task_id"]: row for row in rows}

    def start(label):
        tid = cycle("start", title=TITLE + " " + label)["id"]
        d[label] = tid
        return tid, call(f"/tasks/{tid}/skills")["active"]

    def work(label, spec, expected_code, *, cold=False):
        tid, skills = start(label)
        assert len(skills) == (0 if cold else 1)
        path = f"/tasks/{tid}/events"
        body = V1 if cold else skills[0]["body"]
        link = (
            {}
            if cold
            else dict(
                skill_id=skills[0]["candidate_id"], skill_digest=skills[0]["digest"]
            )
        )
        check = "work-" + label
        refs = []

        def event(seq, kind, content, policy, **extra):
            data = dict(
                run_id="run-" + label,
                seq=seq,
                kind=kind,
                content=content,
                patch_digest=hashlib.sha256(policy.encode()).hexdigest(),
                **extra,
            )
            if seq == 2 and link:
                call(path, dict(data, skill_digest="invalid"), 409)
            raw = call(path, data)
            assert not raw["duplicate"] and call(path, data)["duplicate"]
            refs.append(raw["raw_id"])

        if cold:
            code, detail = bench.execute("", spec)
            assert code == 1
            event(
                0,
                "test",
                check + "\n" + json.dumps(detail),
                "",
                phase="baseline",
                exit_code=code,
            )
        event(1, "patch", body, body, required_checks=[check])
        code, detail = bench.execute(body, spec)
        assert code == expected_code
        d[label + "_http"] = [r["status"] for r in detail["requests"]]
        event(
            2,
            "test",
            check + "\n" + json.dumps(detail),
            body,
            phase="final",
            exit_code=code,
            **link,
        )
        done = dict(task_id=tid, outcome="failure" if code else "success", reason=check)
        result = cycle("finish", **done)
        assert cycle("finish", **done)["improvement"] == result["improvement"]
        trace = call(f"/tasks/{tid}/trace")
        assert trace["verification"] == ("failed" if code else "passed")
        if cold:
            assert trace["historical_verification"] == "failed"
        else:
            assert trace["skill_feedback"][0]["candidate_id"] == link["skill_id"]
        d[label + "_refs"] = refs
        return result["improvement"]

    def wiki(label, **fields):
        path = "/tasks/" + d[label] + "/digest/"
        change = dict(
            reason="本地请求序列与预期对照", source_refs=d[label + "_refs"], **fields
        )
        p = call(path + "preview", dict(proposal=change))
        assert queue()[d[label]]["state"] == "wiki_review"
        result = call(
            path + p["id"] + "/decision", dict(approve=True, confirmed_by="alice")
        )
        assert result["status"] == "applied"
        return result["page_id"]

    def draft(label, body):
        args = dict(
            task_id=d[label],
            title=TITLE,
            text=body,
            reason="按请求角色处理跳转和重试",
            cases=list(bench.VALIDATION),
            page_ids=[d["page"]],
        )
        cid = cycle("draft", **args)["id"]
        assert cid == cycle("draft", **args)["id"]
        return cid

    def validate(cid, expected):
        from unittest.mock import patch
        import llm
        import skill_review
        fake = llm.FakeLLM('{"ref":"dynamic-1","suggestion":"复核重定向策略"}')
        path = f"/skills/{cid}/validate"
        preview = call(path, dict(confirmed=False))["preview"]
        assert preview["configured"]
        options = preview["options"]
        if stage == "resume":
            assert preview["resume"]
        if expected == (4,5):
            options = dict(dynamic=True, scenarios=2, repeat=True, agent=True)
            assert client.put(url + "/skill-review-settings",json={**options,"scenarios":6}).status_code == 422
            assert client.put(url + "/skill-review-settings",json=options).status_code == 200
            assert call(path, dict(confirmed=False))["preview"]["options"] == options
            call(path, dict(confirmed=True),409)
        with patch.object(bench,"scenarios",wraps=bench.scenarios) as builder, \
             patch.object(bench,"evaluate",wraps=bench.evaluate) as check, \
             patch.object(llm,"get_llm",return_value=fake) as model:
            call(path, dict(confirmed=False))
            assert not (builder.called or check.called or model.called)
            result = call(path, dict(confirmed=True,options=options))
            assert check.call_count == (0 if preview["resume"] else 28 if options["repeat"] else 12)
            assert builder.call_count == int(options["dynamic"])
            assert len(fake.calls) == int(options["agent"])
            assert model.called == options["agent"]
        report = result["report"]
        assert (report["before"], report["after"]) == expected
        d.setdefault("reports", {})[cid] = report
        assert (
            call("/tasks/" + result["validation_task_id"] + "/trace")["status"]
            == "excluded"
        )
        call(path, dict(confirmed=True), 409)
        assert result["candidate"]["status"] == "reviewing" and not result["candidate"]["trial"]["active"]
        assert report["plan"]["options"] == options
        assert len(report["checks"].get("dynamic", [])) == (2 if options["dynamic"] else 0)
        assert bool(report["checks"].get("repeat")) == options["repeat"]
        assert report["checks"]["fixed"][0]["candidate_evidence"]
        if options["agent"]:
            assert report["plan"]["advice"]["case"] == report["checks"]["dynamic"][0]["case"]
            assert queue()[d["C"]]["state"] == "awaiting_review"
            invalid = llm.FakeLLM('{"ref":"missing-99","suggestion":"无依据"}')
            assert "error" in skill_review.advice(report, V2, invalid)
            for key in ("dynamic", "repeat"):
                copy = json.loads(json.dumps(report))
                copy["checks"][key][0].update(baseline=True, candidate=False)
                if key == "repeat":
                    copy["checks"][key][0]["candidate"] = not copy["checks"]["fixed"][0]["candidate"]
                skill_review.summarize(copy, copy["plan"], copy["checks"])
                assert not copy["eligible"]
        else:
            assert "advice" not in report["plan"]
        endpoint = "/candidates/" + cid + "/review"
        decision = dict(action="accept", reviewer="alice", validation_task_id=report["task_id"])
        assert client.post(endpoint,json={**decision,"validation_task_id":"wrong"}).status_code == 409
        if not report["eligible"]:
            assert client.post(endpoint,json=decision).status_code == 409
            decision["action"]="reject"
        response=client.post(endpoint,json=decision)
        assert response.status_code == 200, response.text
        return response.json()["status"]

    if stage == "freeze":
        empty, _ = start("empty")
        assert (
            cycle("finish", task_id=empty, outcome="success", reason="仅摘要")[
                "improvement"
            ]["state"]
            == "insufficient_evidence"
        )
        assert work("A", bench.WORK["probe"], 0, cold=True)["state"] == "pending"
    elif stage == "review":
        assert len(queue()) == 2 and queue()[d["A"]]["state"] == "pending"
        assert client.get(
            url + "/improvements", headers={"Authorization": ""}
        ).status_code in (401, 403)
        d["page"] = wiki(
            "A",
            op="create",
            title="HTTP 请求角色",
            body="监控需要原始状态，不跟随重定向。",
        )
        assert queue()[d["A"]]["state"] == "wiki_applied"
        bad = draft("A", '{"monitor":{"follow":false,"retry":[503]}}')
        assert validate(bad, (3, 3)) == "rejected"
        assert queue()[d["A"]]["state"] == "rejected"
        assert not call("/skills")["active"]
        d["v1"] = draft("A", V1)
    elif stage == "gate":
        assert queue()[d["A"]]["state"] == "awaiting_validation"
        # Kill the process after freezing all paired results but before the gate commits.
        import wiki_skill_loop

        wiki_skill_loop._gate = lambda *args: os._exit(37)
        call("/skills/" + d["v1"] + "/validate", dict(confirmed=True))
        raise AssertionError("gate interruption not reached")
    elif stage == "resume":
        previous = queue()[d["A"]]
        assert previous["state"] == "awaiting_gate"
        d["interrupted_validation"] = previous["candidates"][-1]["validation_id"]
        assert validate(d["v1"], (3, 4)) == "accepted"
        assert (
            queue()[d["A"]]["candidates"][-1]["validation_id"]
            == previous["candidates"][-1]["validation_id"]
        )
    elif stage == "reuse":
        assert queue()[d["A"]]["state"] == "published"
        tid, skills = start("read")
        assert skills[0]["candidate_id"] == d["v1"]
        assert not cycle("finish", task_id=tid, reason="只读取")["improvement"][
            "observations"
        ]
        b = work("B", ("monitor", 307, 0, 0), 0)
        assert (
            b["state"] == "reuse_observed"
            and b["observations"][0]["origin_task"] == d["A"]
        )
        c = work("C", bench.WORK["news"], 1)
        assert c["state"] == "counterexample_review"
        d["counterexample"] = c["state"]
        assert (
            wiki(
                "C",
                op="update",
                page_id=d["page"],
                base_revision=0,
                body="监控保留原始状态。正文请求遇 503 重试一次并跟随重定向。",
            )
            == d["page"]
        )
        d["v2"] = draft("C", V2)
        assert validate(d["v2"], (4, 5)) == "accepted"
        assert (
            work("D", ("article", 308, 1, 0), 0)["observations"][0]["origin_task"]
            == d["C"]
        )
        rows = queue()
        assert len(rows) == 6
        assert rows[d["C"]]["candidates"][0]["baseline_id"] == d["v1"]
        assert set(rows[d["A"]]["candidates"][-1]["observed_in"]) == {d["B"], d["C"]}
        assert rows[d["A"]]["state"] == "inactive"
        assert rows[d["C"]]["state"] == "published"
        assert len(rows[d["A"]]["candidates"]) == 2
        impact = call("/skills/impact")["text"]
        for record in rows[d["A"]]["candidates"] + rows[d["C"]]["candidates"]:
            assert impact.count("- candidate: " + record["id"]) == 1
        d["review_queue"] = rows
    d.setdefault("checkpoints", {})[stage] = {
        label: queue()[d[label]]["state"]
        for label in ("A", "B", "C", "D")
        if label in d
    }
    state.write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf8")


def replay():
    with tempfile.TemporaryDirectory(prefix="evolution-chain-") as tmp:
        base = Path(tmp)
        (base / "content").mkdir()
        for args in [
            ("init",),
            ("config", "user.name", "Chain Test"),
            ("config", "user.email", "chain@example.invalid"),
        ]:
            subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)
        for stage in ("freeze", "review", "gate", "resume", "reuse"):
            result = subprocess.run(
                [sys.executable, __file__, tmp, stage], cwd=ROOT, timeout=120
            )
            assert result.returncode == (37 if stage == "gate" else 0), stage
            print("PASS", stage, flush=True)
        return json.loads((base / "progress.json").read_text("utf8"))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        phase(Path(sys.argv[1]), sys.argv[2])
    else:
        replay()
