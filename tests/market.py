"""Real HTTP evaluator and isolated accounts, with no external models."""

from pathlib import Path
import json
import subprocess
import sys
import tempfile
import restart_chain as chain


def check(base):
    (base / "content").mkdir()
    for args in [
        ("init",),
        ("config", "user.name", "Market"),
        ("config", "user.email", "market@example.invalid"),
    ]:
        subprocess.run(["git", "-C", str(base), *args], check=True, capture_output=True)
    for stage in ("freeze", "review"):
        subprocess.run(
            [
                sys.executable,
                str(chain.ROOT / "tests/restart_chain.py"),
                str(base),
                stage,
            ],
            check=True,
        )
    d = json.loads((base / "progress.json").read_text("utf8"))
    c = chain.boot(base)
    import db

    with db._cursor() as cur:
        for name in ("admin", "bob", "carol"):
            cur.execute(
                "INSERT INTO users VALUES(?,?,?,?)",
                (name, "test", "disabled", "admin" if name == "admin" else "user"),
            )
    tokens = {
        n: "Bearer " + db.issue_api_token(n)["token"]
        for n in ("alice", "bob", "admin", "carol")
    }

    def req(user, path, data=None, code=200):
        r = c.request(
            "GET" if data is None else "POST",
            path,
            json=data,
            headers={"Authorization": tokens[user]},
        )
        assert r.status_code == code, (path, r.status_code, r.text[:600])
        return r.json()

    a = "/projects/" + d["pid"]
    assert req("alice", "/workspace/inbox")["work"]
    assert req("alice", a + "/work-review")["pairs"]["improved"] >= 1
    for outsider in ("admin", "bob"):
        assert not any(req(outsider, "/workspace/inbox").values())
    cid = d["v1"]
    queue = "/admin/skill-reviews"

    def submit(user, url, cid, approve=True, pending=False):
        path = url + "/skills/" + cid + "/validate"
        opts = req(user, path, dict(confirmed=False))["preview"]["options"]
        req(user, path, dict(confirmed=True, options=opts))
        data = dict(
            wiki="检查响应状态",
            project_wiki="按请求角色区分跳转" if user == "alice" else "仅对 503 重试",
            raw="重定向返回 302",
            batch_id="abc",
        )
        for _ in range(2):
            assert req(user, url + "/market/submit/" + cid, data)["state"] == "pending"
        req(user, queue, code=403)
        req(
            user,
            "/candidates/" + cid + "/review",
            dict(action="reject", reviewer=user),
            409,
        )
        assert any(
            candidate["id"] == cid and candidate["state"] == "market_pending"
            for i in req(user, url + "/improvements")
            for candidate in i["candidates"]
        )
        r = next(r for r in req("admin", queue) if r["id"] == cid)
        assert r["id"] == cid and r["report"]["eligible"]
        path = queue + "/" + cid + "/decision"
        dec = dict(
            approve=approve,
            digest=r["reviewed_digest"],
            reason="" if approve else "规则缺少适用边界",
        )
        req(user, path, dec, 403)
        req("admin", path, dict(dec, digest="stale"), 409)
        if pending:
            return path, dec
        out = req("admin", path, dec)
        assert req("admin", path, dec) == out
        req("admin", path, dict(dec, approve=not approve, reason="已决定"), 409)
        return out

    # Exercise both incremental migrations on populated project data.
    def snapshot():
        with db._cursor() as cur:
            return {
                table: [tuple(r) for r in cur.execute("SELECT * FROM " + table)]
                for table in (
                    "raw_sources",
                    "wiki_pages",
                    "knowledge_candidates",
                    "wiki_skill_trials",
                    "task_skill_pins",
                    "market_versions",
                )
            }

    for old in (2, 3):
        before = snapshot()
        with db._cursor() as cur:
            cur.execute("DROP TABLE market_rules")
            if old == 2:
                cur.execute("DROP TABLE market_citations")
            cur.execute(f"PRAGMA user_version={old}")
        db.init_db()
        db.init_db()
        assert before == snapshot()
        assert req("alice", a + "/market")["decision"] is None
        if old == 2:
            first = submit("alice", a, cid)
    assert req("admin", "/projects") == []
    v = first["version_id"]
    b = (
        "/projects/"
        + req("bob", "/projects", dict(name="B", owner="bob"), 201)["project"]["id"]
    )
    assert "重定向返回" not in str(req("bob", "/market/skills"))
    path = b + "/market/" + v
    assert (
        req("bob", b + "/market/discover?query=HTTP")["matches"][0]["version_id"] == v
    )
    sys.path.insert(0, str(chain.ROOT / "mcp_server"))
    import workspace_flow

    def work(action, **args):
        def http(route, payload=None, query=None):
            return req("bob", route + ("?query=HTTP" if query else ""), payload)

        return workspace_flow.run(
            "test",
            "bob",
            base / "test-device",
            "a" * 64,
            "b" * 64,
            dict(action=action, title="HTTP", **args),
            http,
        )

    assert work("bind", project_id=b.split("/")[-1], confirmed=True)["matches"]
    assert work("begin")["state"] == "ask_reuse"
    assert not work("decline", versions=[v], confirmed=True)["matches"]
    assert not work("open")["matches"]
    assert work("remember_again", confirmed=True)["matches"]
    req(
        "bob",
        b + "/market/adopt",
        dict(
            choices=[
                dict(version_id=v, enable=True, refs=["raw"]),
                dict(version_id="version_000000000000", enable=True),
            ]
        ),
        404,
    )
    assert (
        not req("bob", b + "/market")["refs"]
        and not req("bob", b + "/skills")["active"]
    )
    assert not work("use", versions=[v], confirmed=True)["matches"]
    local = req("bob", b + "/skills")["active"][0]["candidate_id"]
    assert not req("bob", b + "/market")["refs"]
    req("bob", path + "/bind", dict(enable=False, refs=["raw", "project_wiki"]))
    assert len(req("bob", b + "/market")["refs"]) == 2
    assert len(work("open")["references"]) == 2
    assert req("bob", b + "/skills")["active"][0]["candidate_id"] == local
    from unittest.mock import patch
    from dsh.workshop import http_bench as bench
    import llm, hashlib

    req("bob", b + "/learning", dict(enabled=True))

    tid = req(
        "bob", b + "/skill-cycle", dict(action="start", title=chain.TITLE + " B")
    )["id"]
    task = b + "/tasks/" + tid
    skill = req("bob", task + "/skills")["active"][0]
    assert not req("bob", task + "/record")["skills"]["used"]
    req("alice", task + "/record", code=403)
    digest = hashlib.sha256(chain.V1.encode()).hexdigest()
    code, detail = bench.execute(chain.V1, bench.WORK["news"])
    assert code == 1
    raw = []
    for event in (
        dict(seq=1, kind="patch", content=chain.V1, required_checks=["work-B"]),
        dict(
            seq=2,
            kind="test",
            content="work-B\n" + json.dumps(detail),
            phase="final",
            exit_code=code,
            skill_id=local,
            skill_digest=skill["digest"],
        ),
    ):
        raw.append(
            req(
                "bob",
                task + "/events",
                dict(run_id="run-B", patch_digest=digest, **event),
            )["raw_id"]
        )
    source_url = task + "/events/" + raw[0]
    assert req("bob", source_url)["id"] == raw[0]
    req("alice", source_url, code=403)
    req(
        "bob",
        b + "/skill-cycle",
        dict(
            action="finish",
            task_id=tid,
            outcome="failure",
            reason="503",
            used_references=[dict(version_id=v, kind="raw")],
        ),
    )
    source = next(
        e
        for e in req("bob", task + "/trace")["events"]
        if e["run_id"] == "delivery_" + tid and e["seq"] == 3
    )
    raw.append(source["raw_id"])
    preview = req(
        "bob",
        task + "/digest/preview",
        dict(
            proposal=dict(
                op="create",
                title="重试",
                body="正文请求遇 503 重试一次",
                source_refs=raw,
                reason="请求失败",
            )
        ),
    )
    page = req(
        "bob",
        task + "/digest/" + preview["id"] + "/decision",
        dict(approve=True, confirmed_by="bob"),
    )
    cite = dict(page_id=page["page_id"], revision=page["revision"], kind="raw")
    citations = req("bob", b + "/market")["citations"]
    assert (
        len(citations) == 1
        and citations[0]["version_id"] == v
        and citations[0]["kind"] == "raw"
    )
    req("bob", path + "/cite", dict(cite, revision=99), 409)
    req("bob", path + "/cite", cite)
    assert len(req("bob", b + "/market")["citations"]) == 1
    propose = dict(
        consent=True, task_id=tid, cases=list(bench.VALIDATION), request_id="first"
    )
    fake = llm.FakeLLM(
        json.dumps(
            dict(
                items=[
                    dict(
                        title=chain.TITLE,
                        body=json.loads(chain.V2),
                        pages=["P1"],
                        reason="503",
                    ),
                    *[
                        dict(
                            title=title,
                            body=json.loads(chain.V1),
                            pages=["P1"],
                            reason="检查跳转",
                        )
                        for title in [
                            "监控跳转检查",
                            "请求角色核对",
                            "状态码核对",
                            "错误修订",
                        ]
                    ],
                    dict(title="补充", decision="defer", reason="不足"),
                ]
            )
        )
    )
    with patch.object(llm, "get_llm", return_value=fake):
        req("bob", b + "/market/propose", dict(propose, consent=False), 403)
        batch = req("bob", b + "/market/propose", propose)
        assert (
            req("bob", b + "/market/propose", propose) == batch and len(fake.calls) == 1
        )
    # Two independent reports race to publish against v1.
    from concurrent.futures import ThreadPoolExecutor

    rival = llm.FakeLLM(
        json.dumps(
            dict(
                items=[
                    dict(
                        title=chain.TITLE,
                        body=json.loads(chain.V2),
                        pages=["P1"],
                        reason="另一份修订",
                    )
                ]
            )
        )
    )
    with patch.object(llm, "get_llm", return_value=rival):
        other = req("bob", b + "/market/propose", dict(propose, request_id="rival"))[
            "ids"
        ][0]
    requests = [
        submit("bob", b, item, pending=True) for item in (batch["ids"][0], other)
    ]

    def approve_once(pair):
        path, dec = pair
        return c.post(path, json=dec, headers={"Authorization": tokens["admin"]})

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(approve_once, requests))
    assert sorted(r.status_code for r in responses) == [200, 409], [
        r.text for r in responses
    ]
    second = next(r.json() for r in responses if r.status_code == 200)
    stale = next(r for r in req("admin", queue) if r["state"] == "pending")
    assert stale["outdated"]
    req(
        "admin",
        queue + "/" + stale["id"] + "/decision",
        dict(approve=False, digest=stale["reviewed_digest"], reason="请对照 v2 重验"),
    )
    assert second["skill_id"] == first["skill_id"] and second["number"] == 2
    assert req("bob", "/market/skills")[0]["versions"][1]["feedback"]["failed"] == 1
    for user in ("admin", "alice"):
        req(user, b + "/work-review", code=403)
    report = req("bob", b + "/work-review")
    assert report["totals"] == dict(passed=0, failed=1, unverified=0), report
    assert report["tasks"][0]["versions"] == [v]
    assert report["versions"][0]["failed"] == 1
    assert not req("bob", "/workspace/inbox")["maintenance"][0]["blocking"]
    # Each release adds independent validation; only authorized reviewers see task evidence.
    sid = first["skill_id"]
    space = "/skills/" + sid + "/space"
    notes = "/skills/" + sid + "/notes"
    rows = req("bob", space)["raw"]
    assert [r["number"] for r in req("bob", space)["validations"]] == [2, 1]
    assert len(rows) == 1 and not req("admin", space)["raw"]
    req(
        "bob",
        notes,
        dict(
            topic="无效",
            body="无效",
            base_revision=0,
            version_id=second["version_id"],
            evidence=[v],
            confirmed=True,
        ),
        403,
    )
    assert [r["raw_id"] for r in rows if r["task_id"] == tid] == [raw[1]]
    assert req("bob", b + "/raw/" + raw[1])["id"] == raw[1]
    req("alice", b + "/raw/" + raw[1], code=403)
    proposal = dict(
        topic="适用边界",
        body="遇到 503 时应停止重试并记录原因。",
        version_id=second["version_id"],
        base_revision=0,
        evidence=[raw[1]],
        confirmed=True,
    )
    req("alice", notes, proposal, 403)
    req("bob", notes, dict(proposal, evidence=["unknown"]), 403)
    note = req("bob", notes, proposal)["id"]
    assert req("admin", "/workspace/inbox")["topics"][0]["id"] == note
    assert not req("alice", space)["notes"]
    decision = "/admin" + notes + "/" + note
    req("bob", decision, dict(approve=True), 403)
    req("admin", decision, dict(approve=True))
    req("admin", decision, dict(approve=True), 409)
    req("bob", notes, proposal, 409)
    for viewer in ("alice", "admin"):
        view = req(viewer, space)
        assert raw[1] not in json.dumps(view) and tid not in json.dumps(view)
        assert view["notes"][0]["restricted"] == 1
    update = req(
        "bob",
        notes,
        dict(proposal, body="新的边界", base_revision=1, evidence=[raw[1]]),
    )["id"]
    req("admin", "/admin" + notes + "/" + update, dict(approve=True))
    assert [r["revision"] for r in req("bob", space)["notes"]] == [2, 1]
    import skill_space

    with db._cursor() as cur:
        assert not skill_space.context(
            cur, local
        )  # v1 cannot inherit v2 recommendations
        cur.execute("PRAGMA user_version=6")
    db.init_db()
    assert len(req("bob", space)["raw"]) == len(rows)
    original = req(
        "bob",
        b + "/raw",
        dict(
            source_type="human_document", summary="项目内部资料", content="仅本地查看"
        ),
        201,
    )
    example = dict(version_id=v, raw_ids=[original["id"]], category="反例")
    req("bob", b + "/skill-examples", example, 409)
    doc = req(
        "bob",
        b + "/raw",
        dict(
            source_type="human_document",
            summary="项目内部资料",
            content="仅本地查看",
            task_id=tid,
        ),
        201,
    )
    example["raw_ids"] = [doc["id"]]
    req(
        "bob",
        b + "/skill-examples",
        dict(example, version_id=second["version_id"]),
        409,
    )
    for _ in range(2):
        assert req("bob", b + "/skill-examples", example)["skill_id"] == sid
    req("bob", b + "/skill-examples", dict(example, raw_ids=[raw[1]]), 409)
    req("alice", a + "/skill-examples", example, 404)
    personal = req("bob", space)["raw"]
    assert len(personal) == len(rows) + 1 and any(
        r["category"] == "反例" for r in personal
    )
    assert "项目内部资料" not in str(req("admin", space))
    # Repeated links to the original check must not increase support.
    import skill_market

    with db._cursor() as cur:
        packet = json.loads(
            cur.execute(
                "SELECT packet FROM task_consolidations WHERE task_id=?", (tid,)
            ).fetchone()[0]
        )
    evidence = packet["skill_feedback"][0]
    with db._cursor() as cur:
        cur.execute("SAVEPOINT duplicate_feedback")
        try:
            cur.execute("UPDATE task_consolidations SET packet=? WHERE task_id=?",
                        (json.dumps(dict(packet, skill_feedback=[evidence, evidence])), tid))
            assert skill_market.feedback(cur)[v] == dict(tasks=1, passed=0, failed=1)
            # A stale index entry cannot override the digest in the frozen packet.
            cur.execute("UPDATE task_consolidations SET packet=? WHERE task_id=?",
                        (json.dumps(dict(packet, skill_feedback=[dict(evidence, digest="old")])), tid))
            assert v not in skill_market.feedback(cur, [v])
        finally:
            cur.execute("ROLLBACK TO duplicate_feedback")
            cur.execute("RELEASE duplicate_feedback")
    used = req("bob", task + "/record")["skills"]["used"]
    assert len(used) == 1 and used[0]["release"]["version_id"] == v
    assert used[0]["failed"] == 1 and not used[0]["passed"]
    assert req("bob", task + "/skills")["active"][0]["candidate_id"] == local
    assert req("alice", a + "/skills")["active"][0]["candidate_id"] == cid
    upgrade = a + "/market/" + second["version_id"] + "/bind"
    req("alice", upgrade, dict(enable=True), 409)
    req("alice", upgrade, dict(enable=True, replace=v))
    assert req("alice", a + "/skills")["active"][0]["body"] == chain.V2
    with db._cursor() as cur:
        upgraded = req("alice", a + "/skills")["active"][0]
        assert (
            skill_space.context(cur, upgraded["candidate_id"])[0]["body"] == "新的边界"
        )
    rollback = a + "/market/" + v + "/rollback"
    req("alice", rollback, dict(replace=v), 409)
    req("alice", rollback, dict(replace=second["version_id"]))
    assert req("alice", a + "/skills")["active"][0]["body"] != chain.V2
    req("alice", upgrade, dict(enable=True, replace=v))
    edit = "/admin/skills/" + first["skill_id"] + "/wiki"
    req("admin", edit, dict(text="重试边界", revision=2))
    req("admin", edit, dict(text="覆盖", revision=2), 409)
    assert req("bob", "/market/skills")[0]["wiki"][0]["revision"] == 3
    project_c = (
        "/projects/"
        + req("carol", "/projects", dict(name="C", owner="carol"), 201)["project"]["id"]
    )
    market = project_c + "/market"
    source_a = dict(version_id=v, kind="project_wiki")
    source_b = dict(version_id=second["version_id"], kind="project_wiki")
    rule = dict(
        revision=0,
        sources=[source_a, source_b],
        rule="按角色判断跳转，503 只重试一次",
        confirmed=True,
    )
    req("carol", market + "/rule", rule, 409)
    req("carol", market + "/" + v + "/bind", dict(enable=True), 409)
    for source in (source_a, source_b):
        req(
            "carol",
            market + "/" + source["version_id"] + "/bind",
            dict(enable=False, refs=["project_wiki"]),
        )
    assert not req("carol", project_c + "/skills")["active"]
    req("carol", market + "/rule", dict(rule, confirmed=False), 422)
    req("carol", market + "/rule", dict(rule, sources=[], rule="独立核对"))
    assert not req("carol", market + "/discover")["references"]
    req("carol", market + "/rule", rule, 409)
    req("carol", market + "/rule", dict(rule, revision=1))
    assert len(req("carol", market + "/discover")["references"]) == 2
    req("carol", market + "/drop", source_b)
    assert req("carol", "/workspace/inbox")["maintenance"][0]["blocking"]
    assert not req("carol", market + "/discover")["decision"]["valid"]
    req("carol", market + "/rule", dict(rule, revision=3, sources=[source_a]))
    req("bob", path + "/revoke", {}, 403)
    req("alice", a + "/market/" + v + "/revoke", {})
    assert req("bob", "/workspace/inbox")["maintenance"][0]["blocking"]
    assert not req("admin", "/workspace/inbox")["maintenance"]
    assert all(
        r["revoked"] and not r["text"] for r in req("bob", b + "/market")["refs"]
    )
    result = req("carol", market + "/discover")
    assert not result["decision"]["valid"] and not result["decision"]["rule"]
    assert not result["references"] and "按请求角色区分跳转" not in str(result)
    assert len(batch["ids"]) == 5 and len(batch["notes"]) == 1
    for item in batch["ids"][1:4]:
        assert submit("bob", b, item)["number"] == 1
    assert submit("bob", b, batch["ids"][4], False) == dict(state="returned")
    assert any(
        r["state"] == "returned" and r["reason"] == "规则缺少适用边界"
        for r in req("bob", b + "/market")["submissions"]
    )
    catalog = req("carol", "/market/skills")
    assert len(catalog) == 4 and sum(len(s["versions"]) for s in catalog) == 5
    assert all(s["wiki"] and s["title"] != "错误修订" for s in catalog)
    for user, allowed in (
        ("admin", set()),
        ("alice", {a.split("/")[-1]}),
        ("bob", {b.split("/")[-1]}),
    ):
        entries = [
            e
            for item in req(user, "/market/skills")
            for release in item["versions"]
            for e in release["activity"]
        ]
        assert {e["project_id"] for e in entries} == allowed
        if user == "bob":
            assert any(
                any(t["id"] == tid for t in e["tasks"]) and e["pages"] for e in entries
            )
    for kind in ("raw", "project_wiki"):
        req("bob", b + "/market/drop", dict(version_id=v, kind=kind))
    assert not req("bob", "/workspace/inbox")["maintenance"]
    check_maintenance(req, a, b, space, sid, upgraded)
    print("market OK")


def check_maintenance(req, a, b, space, sid, upgraded):
    import skill_maintainer as agent
    import db, skill_space
    from unittest.mock import patch

    prompt = []

    def work(user, path, label, code, used=True):
        tid = req(
            user,
            path + "/skill-cycle",
            dict(action="start", title=chain.TITLE, mode="skills"),
        )["id"]
        task = path + "/tasks/" + tid
        active = req(user, task + "/skills")["active"]
        s = next(x for x in active if x["title"] == chain.TITLE)
        req(
            user,
            task + "/events",
            dict(
                run_id="actual",
                seq=0,
                kind="input",
                content="UNRELATED_PROJECT_MATERIAL",
            ),
        )
        extra = (
            dict(skill_id=s["candidate_id"], skill_digest=s["digest"]) if used else {}
        )
        record = req(
            user,
            task + "/events",
            dict(
                run_id="actual",
                seq=1,
                kind="test",
                exit_code=code,
                content=label,
                **extra,
            ),
        )
        if label == "DUAL_FIRST":
            other = next(x for x in active if x["title"] != chain.TITLE)
            req(
                user,
                task + "/events",
                dict(
                    run_id="actual",
                    seq=2,
                    kind="test",
                    exit_code=1,
                    skill_id=other["candidate_id"],
                    skill_digest=other["digest"],
                    content="DUAL_SECOND",
                ),
            )
        req(
            user,
            path + "/skill-cycle",
            dict(
                action="finish",
                task_id=tid,
                outcome="failure" if code else "success",
                reason="done",
            ),
        )
        return record["raw_id"]

    def respond(messages, **kwargs):
        data = json.loads(messages[1]["content"])
        prompt.append(data)
        assert "UNRELATED" not in messages[1]["content"]
        checks = data["sources"]

        def entries(passed):
            return [
                dict(text="核对返回值", refs=[k])
                for k, r in checks.items()
                if r["passed"] == passed
            ]

        return json.dumps(
            dict(
                lessons=entries(True),
                counterexamples=entries(False),
                boundaries=[dict(text="仅在已测场景中成立", refs=list(checks))],
                changes=[],
            )
        )

    req("admin", b + "/skill-learning", dict(enabled=True), 403)
    assert not agent.tick()
    for user, path in [("alice", a), ("bob", b)]:
        req(user, path + "/skill-learning", dict(enabled=True))
    work("alice", a, "UNRELATED_PIN_ONLY", 0, False)
    assert not agent.tick()
    one = work("alice", a, "FIRST_PASS", 0)
    two = work("bob", b, "SECOND_FAILURE", 1)
    with patch("llm.get_llm") as factory:
        factory.return_value.chat.side_effect = respond
        assert agent.tick() and not agent.tick()
        assert len(prompt) == 1
        records = prompt[0]["sources"].values()
        assert {x["check"] for x in records} == {"FIRST_PASS", "SECOND_FAILURE"}
        assert len({x["project"] for x in records}) == 2
        assert "FIRST_PASS" not in str(req("admin", space))
        agent_note = next(x for x in req("admin", space)["notes"] if x["automatic"])
        assert agent_note["restricted"] == 2 and "反例" in agent_note["body"]
        assert all(not x["automatic"] for x in req("alice", space)["notes"])

        def decide(note):
            req(
                "admin",
                "/admin/skills/" + sid + "/notes/" + note["id"],
                dict(approve=True),
            )

        decide(agent_note)
        for user, key in [("alice", one), ("bob", two)]:
            x = next(x for x in req(user, space)["notes"] if x["automatic"])
            assert x["evidence"] == [key] and x["restricted"] == 1
        with db._cursor() as c:
            assert any(
                x["topic"] == agent.TOPIC
                for x in skill_space.context(c, upgraded["candidate_id"])
            )
        work("alice", a, "MORE", 0)
        assert agent.tick() and prompt[-1]["previous"]
        n = req("admin", space)["notes"][0]
        assert n["revision"] == 2
        req("alice", a + "/skill-learning", dict(enabled=False))
        assert req("admin", space)["notes"][0]["state"] == "rejected"
        assert not agent.tick()
        work("bob", b, "MALFORMED", 1)
        factory.return_value.chat.side_effect = lambda *a, **kw: "{}"
        assert agent.tick() and not agent.tick()
        assert req("bob", b + "/learning")["skill_wiki"]["skills"][0]["failed"] == 1
        with db._cursor() as c:
            c.execute("UPDATE skill_agent_items SET retry_at=0")

        def revoke(*args, **kwargs):
            req("bob", b + "/skill-learning", dict(enabled=False))
            return respond(*args, **kwargs)

        factory.return_value.chat.side_effect = revoke
        assert not agent.tick()
        assert not [x for x in req("admin", space)["notes"] if x["state"] == "pending"]

        req("bob", b + "/skill-learning", dict(enabled=True))
        work("bob", b, "DUAL_FIRST", 0)
        factory.return_value.chat.side_effect = respond
        prompt.clear()
        assert agent.tick() and agent.tick() and not agent.tick()
        assert len(prompt) == 2 and len({x["skill"] for x in prompt}) == 2
        assert {tuple(r["check"] for r in x["sources"].values()) for x in prompt} == {
            ("DUAL_FIRST",),
            ("DUAL_SECOND",),
        }
        assert all(
            ("DUAL_FIRST" in str(x["sources"])) == (x["skill"] == chain.TITLE)
            for x in prompt
        )
        # An ungrounded claim, a fabricated reference, or a success dressed up as a failure must fail.
        sources = {"R1": {"passed": True, "version": 1}}
        for field, ref in [("counterexamples", "R1"), ("lessons", "R99")]:
            data = dict(lessons=[], counterexamples=[], boundaries=[], changes=[])
            data[field] = [dict(text="错误结论", refs=[ref])]
            try:
                agent.render(json.dumps(data), sources)
            except ValueError:
                continue
            raise AssertionError("unsupported statement accepted")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
