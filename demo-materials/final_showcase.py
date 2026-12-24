"""Independent local course demo. Each run gets its own directory and synthetic users."""

import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import sys

from fastapi.testclient import TestClient
import uvicorn
import space_preview as preview
from warehouse_content import TEAMS, AGENTS
import warehouse_cases as cases

ROOT = Path(__file__).resolve().parents[1]


def seed(app, folder, logins):
    clients = preview.seed(app, logins=logins)
    for name in (
        "fulfill",
        "sre",
        "service",
        "tester",
        "analyst",
        "intern",
        "planner",
        "ops",
    ):
        password = logins[name] = secrets.token_urlsafe(14)
        preview.run.add_user(name, password=password)
        client = clients[name] = TestClient(app)
        auth = client.post("/auth/login", json=dict(username=name, password=password))
        auth.raise_for_status()
        client.headers["Authorization"] = "Bearer " + auth.json()["token"]

    def call(path="", body=None, user="lead", **params):
        r = clients[user].request(
            "GET" if body is None else "POST", "/desk" + path, json=body, params=params
        )
        if not r.is_success:
            raise RuntimeError(user, path, r.status_code, r.text[:300])
        return r.json()

    def approve(r):
        call(
            "/market/review/" + r["review"],
            dict(action="approve", comment="仅含虚构演练资料，已核对用途和公开范围。"),
            "market",
        )

    def invite(team, user, owner, role="member"):
        key = call(
            "/spaces/" + team + "/invite", dict(username=user, role=role), owner
        )["id"]
        call("/requests/" + key, dict(accept=True), user)

    def publish(team, user, kind, content, second=None, listed=True):
        def serialize(val):
            return val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)

        key = call(
            "/skills/create/" + team,
            dict(kind=kind, content=serialize(content), submit=True),
            user,
        )["id"]
        url = "/skills/" + key
        call(
            url + "/action",
            dict(action="publish", revision=1, release="首版流程与验收条件"),
            user,
        )
        if second:
            call(
                url + "/draft",
                dict(
                    kind=kind,
                    content=serialize(second),
                    revision=2,
                    submit=True,
                    summary="补齐边界和复核条件",
                ),
                user,
            )
            call(
                url + "/action",
                dict(action="publish", revision=3, release="补充异常处理和复核步骤"),
                user,
            )
        if listed:
            approve(
                call(
                    url + "/action",
                    dict(action="list", revision=4 if second else 2),
                    user,
                )
            )
        return key

    books = []
    spaces = []
    projects = []
    listings = []
    docs = []
    pages = []
    links = 0
    for i, (team_name, who, project, phase, book, topics) in enumerate(TEAMS):
        team = call("/spaces", dict(name=team_name), who)["id"]
        spaces.append(team)
        path = "/spaces/" + team
        if not i:
            for member in ("dev", "tester", "analyst", "planner", "ops", "intern"):
                invite(team, member, who, "viewer" if member == "intern" else "member")
        else:
            invite(team, "dev", who)
        settings = dict(
            name=project,
            manager=who,
            status="进行中",
            stack="库存 · 订单 · 仓储",
            goal=topics[0][1],
        )
        pid = call(
            path + "/projects", dict(settings, phase="开发" if not i else phase), who
        )["project_id"]
        if not i:
            call(
                path + "/ipd",
                dict(
                    settings,
                    phase=phase,
                    revision=1,
                    note="修复安全库存扣减遗漏，进入重放与灰度验证。",
                ),
                who,
                project_id=pid,
            )
        projects.append(pid)
        lid = call(
            path + "/libraries",
            dict(
                name=book,
                options=dict(
                    description=project + "，覆盖库存预留、异常核验与复用。",
                    strategy="hybrid",
                    embedding_model="local",
                    wiki=True,
                    automation="off",
                    focus=["事故复盘", "验收规则"],
                ),
            ),
            who,
        )["id"]
        books.append(lid)
        refs = []
        for j, (title, *facts) in enumerate(topics):
            ids = []
            for k, (label, fact) in enumerate(
                zip(("业务背景", "核验记录", "处理准则"), facts)
            ):
                doc = call(
                    "/" + lid + "/documents",
                    dict(
                        title=title + " · " + label,
                        folder=title,
                        tags=["库存", project, label],
                        body=f"# {title}｜{label}\n\n{fact}\n\n## 复核时要看什么\n\n{facts[(k + 1) % 3]}\n\n关联项目：{project}。记录编号 BC-{i + 1}{j + 1}{k + 1}，仅供虚构演练。",
                    ),
                    who,
                )["id"]
                ids.append(doc)
                docs.append(doc)
            refs.append(ids)
        for j, (title, first, evidence, rule) in enumerate(topics):
            related = " · ".join(
                "[[" + topics[n][0] + "]]"
                for n in sorted({(j + 1) % len(topics), (j - 1) % len(topics)})
            )
            page = call(
                "/" + lid + "/pages",
                dict(
                    title=title,
                    refs=refs[j],
                    body=f"## 背景\n{first} [1]\n\n## 现有证据\n{evidence} [2]\n\n## 建议\n{rule} [3]\n\n## 相关主题\n{related}",
                ),
                who,
            )
            pages.append(page["id"])
        graph = call("/" + lid + "/graph", user=who)
        assert graph["links"]
        links += len(graph["links"])
        call(
            path + "/ipd/picks",
            dict(revision=2 if not i else 1, resources=[lid]),
            who,
            project_id=pid,
        )
        listing = call(
            "/catalog/publish/" + lid,
            dict(
                title=book,
                description=project + "。" + topics[0][1],
                tags="库存 仓配",
                revision=0,
            ),
            who,
        )
        approve(listing)
        listings.append(listing["id"])
        print("已初始化", team_name, book, len(graph["links"]), flush=True)
        if i:
            call(
                "/contexts",
                dict(
                    name=project,
                    space=team,
                    project_id=pid,
                    libraries=[lid],
                    activate=True,
                ),
                who,
            )
            prompt = dict(
                name=topics[0][0] + "检查表",
                description=project + "，用于库存验证和大促防超卖检查。",
                tags=["库存", "防超卖"],
                phases=["验证"],
                template=topics[0][1] + "\n" + topics[0][2],
            )
            publish(
                team,
                who,
                "prompt",
                prompt,
                dict(prompt, template=prompt["template"] + "\n" + topics[0][3]),
            )
            name = [
                "",
                "replay-orders",
                "audit-dispatch",
                "verify-rollout",
                "handoff-cases",
            ][i]
            text = f"---\nname: {name}\ndescription: 库存验证 · {project}\n---\n\n## 操作流程\n{topics[0][1]}\n\n{topics[0][2]}"
            skill_id = publish(
                team, who, "skill", text, text + "\n\n## 复核\n" + topics[0][3]
            )
            for release in (1, 2):
                endpoint = f"/skills/{skill_id}/versions/{release}/assessment"
                digest = call(endpoint, user=who)["digest"]
                rules = [
                    dict(path="SKILL.md", op="contains", text=t)
                    for t in ("操作流程", topics[0][2], "## 复核")
                ]
                call(
                    endpoint + "/contract",
                    dict(digest=digest, revision=0, rules=rules),
                    who,
                )
                call(endpoint + "/run", dict(digest=digest, revision=1), who)
            call(
                "/quality",
                dict(
                    kind="skill",
                    resource=skill_id,
                    version=2,
                    category="helpful",
                    note="已补齐复核依据，适合联调前检查。",
                ),
                "dev",
            )
    team = spaces[0]
    base = "/spaces/" + team
    context = call(
        "/contexts",
        dict(
            name="北辰仓配 · 防超卖验证",
            space=team,
            project_id=projects[0],
            libraries=[books[0]],
            activate=True,
            search=True,
            description="复核 BC-317 并判断是否恢复灰度。",
        ),
    )["id"]
    for i in (1, 2, 3):
        route = "/catalog/" + listings[i]
        key = call(
            route + "/request",
            dict(target=team, revision=1, reason="跨项目复核 BC-317 的订单与仓库流水"),
            "tester",
        )["id"]
        call("/catalog/decide/" + key, dict(action="submit"))
        call("/catalog/decide/" + key, dict(action="approve"), TEAMS[i][1])
        call(route + "/attach", dict(project=context))
    call(
        "/catalog/" + listings[4] + "/request",
        dict(target=team, revision=1, reason="申请引用一线客服应答规则"),
        "tester",
    )
    for person in ("dev", "tester", "analyst", "planner", "ops", "intern"):
        call(
            "/contexts",
            dict(
                name="防超卖专项 · " + person,
                space=team,
                project_id=projects[0],
                libraries=books[:4],
                activate=True,
            ),
            person,
        )
    call(
        "/assistants/space/" + team,
        dict(
            action="wiki",
            resource="wiki",
            version=1,
            extra="区分实际发货与库存风险，逐条引用仓库、订单与出库证据。",
        ),
    )
    for i, (name, role, task) in enumerate(AGENTS):
        cfg = dict(
            name=name,
            description=task,
            role=role,
            instructions=task + " 资料不足时说明缺口，引用来源，不代替负责人审批。",
            references=[],
            tags=["库存", "仓配"],
            phases=["验证"] if i in (1, 3, 5) else [],
        )
        key = publish(team, "lead", "agent", cfg, listed=i in (1, 3, 6))
        info = call("/skills", sid=key)
        call(
            "/skills/" + key + "/action",
            dict(
                action="enable", revision=info["revision"], version=1, project=context
            ),
        )
        if i in (1, 3, 5):
            call(
                "/assistants/space/" + team,
                dict(
                    action="recommend",
                    resource=key,
                    version=1,
                    phase="验证",
                    project_id=projects[0],
                ),
            )
    call(
        base + "/review",
        dict(
            action="save",
            revision=3,
            number=1,
            edit=0,
            review=dict(
                outcome="已定位 BC-317 库存穿透，仓库在拣货前暂停，没有多发货。",
                lessons="先校验预留状态，再核算安全库存。缺失的观察窗口不能按零处理。",
                followup="由交易保障组补齐第三个观察窗口；仓配团队复核后再讨论放量。",
                items=[dict(id=docs[0], version=1)],
            ),
        ),
        project_id=projects[0],
    )
    print("已初始化智能体和跨空间引用", flush=True)
    policies = []
    for v in [1, 2]:
        policy = dict(deduplicate=True, protect_buffer=v == 2, check_expiry=v == 2)
        text = "---\nname: reserve-inventory\ndescription: 库存预留决策与防超卖校验\n---\n\n"
        text += (
            "已过期请求先重新核验。相同请求返回原单。可用量须扣除预留和安全库存。"
            if v == 2
            else "相同请求返回原单。可用量为现货减去预留。"
        )
        policies.append(
            text
            + "超过可用量即拒绝，否则预留。\n\n```json\n"
            + json.dumps(policy)
            + "\n```"
        )
    sid = publish(team, "lead", "skill", *policies)
    key = call("/skills", sid=sid)["resource_id"]
    suite = dict(
        evaluator=str(Path(cases.__file__).resolve()) + ":evaluate",
        version="BC-317/1",
        environment="离线库存策略回放",
        model="无模型",
        fixed=[r[0] for r in cases.CASES[:8]],
        holdout=[r[0] for r in cases.CASES[8:]],
        public_fixed=True,
    )
    (folder / "suites.json").write_text(
        json.dumps({key: suite}, ensure_ascii=False), encoding="utf8"
    )
    scores = []
    for v in [1, 2]:
        path = f"/skills/{sid}/versions/{v}"
        assessment = path + "/assessment"
        digest = call(assessment)["digest"]
        call(
            assessment + "/contract",
            dict(
                digest=digest,
                revision=0,
                rules=[
                    dict(path="SKILL.md", op="contains", text=t)
                    for t in ("返回原单", "安全库存", "重新核验")
                ],
            ),
        )
        call(assessment + "/run", dict(digest=digest, revision=1))
        trial = path + "/trials"
        record = call(trial, dict(fingerprint=call(trial)["fingerprint"]))["history"][
            0
        ]["result"]
        print("策略回放", v, record.get("scores"), flush=True)
        scores.append(record["scores"]["candidate"])
    assert scores[0] < scores[1] == 12 and record["lost"] == []
    ds = base + "/datasets"
    rows = [
        dict(
            name=n,
            input=f"现货 {s}，预留 {h}，安全库存 {b}，申请 {q}，重复 {d}，已过期 {e}",
            expected=out,
            split="fixed" if i < 8 else "holdout",
        )
        for i, (n, s, h, b, q, d, e, out) in enumerate(cases.CASES)
    ]
    ds += (
        "/"
        + call(
            ds,
            dict(
                name="BC-317 库存预留边界",
                description="8 条常规用例和 4 条留出用例，离线回放 v2 规则。",
                skills=[sid],
                cases=rows,
            ),
        )["id"]
    )
    call(
        ds + "/observations",
        dict(
            call(ds)["targets"][0],
            revision=1,
            outputs=[cases.decide(policies[1], row) for row in cases.CASES],
        ),
    )
    assert all(call(ds)["runs"][0]["passed"])
    call(
        "/skills/" + sid + "/action",
        dict(
            action="enable",
            revision=call("/skills", sid=sid)["revision"],
            version=2,
            project=context,
        ),
    )
    tasks = base + "/quality-center/tasks"
    item = call(
        tasks,
        dict(
            skill=sid,
            version=2,
            assignee="tester",
            note="复核已过期的重复请求是否重新核验。",
        ),
    )["id"]
    call(
        tasks + "/" + item,
        dict(
            action="submit",
            revision=1,
            response="独立回放通过。过期请求先重新核验，普通重放仍返回原单。",
        ),
        "tester",
    )
    gate = publish(
        team,
        "lead",
        "skill",
        "---\nname: rollout-gate\ndescription: 库存灰度窗口放行检查\n---\n列出最近三个完整五分钟窗口的重复扣减和安全库存穿透次数。缺一窗则继续观察，出现异常立即暂停。给出证据和复核人，不执行发布。",
    )
    call(
        tasks,
        dict(
            skill=gate,
            version=1,
            assignee="dev",
            note="补充第三个线上观察窗口，检查是否存在重复扣减。",
        ),
    )
    for kind, resource, cat, note in [
        ("doc", docs[0], "used", "用于重建事故时间线"),
        ("wiki", pages[0], "helpful", "确认未发生真实多发货"),
        ("skill", sid, "suggest", "建议补充跨仓调拨场景"),
    ]:
        call(
            "/quality",
            dict(
                kind=kind,
                resource=resource,
                version=2 if kind == "skill" else 1,
                category=cat,
                note=note,
            ),
        )
    for body in (
        "## 初判\n11 件申请超过 10 件可用量，需暂停。",
        "## 复核结论\n安全库存穿透 1 件，未发货。离线回放 12 项通过，线上尚缺第三个窗口，维持 5% 灰度。",
    ):
        call(
            "/outputs",
            dict(
                project_id=context,
                name="BC-317 放量评审.md",
                task="防超卖专项验收",
                body=body,
            ),
        )
    call(
        "/skills/create/" + team,
        dict(
            kind="prompt",
            content=json.dumps(
                dict(
                    name="仓配交接简报",
                    description="汇总缺失窗口和待办",
                    template="列出风险、责任人、核对时间和未决证据。",
                    tags=["仓配"],
                    phases=["验证"],
                ),
                ensure_ascii=False,
            ),
            submit=True,
        ),
        "tester",
    )
    runtime = call("/assistants/runtime", dict(project=context))
    assert len(runtime["agents"]) >= 7
    env = next(x for x in call()["contexts"] if x["id"] == context)
    assert set(books[:4]) <= set(env["libraries"]) and env["ipd"]["phase"] == "验证"
    hits = call(
        "/resources/search",
        dict(scope="market", query="库存", project=context, limit=30),
    )
    assert hits["total"] >= 5
    found = call("/search", lid=books[0], q="BC-317", explain=True)
    assert found["hits"]
    return dict(
        team=team,
        context=context,
        library=books[0],
        skill=sid,
        projects=projects,
        docs=len(docs),
        wiki=len(pages),
        links=links,
        scores=scores,
        market_hits=hits["total"],
        agents=len(runtime["agents"]),
        references=len(set(books[1:]) & set(env["libraries"])),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8032)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--harness", action="store_true", help="Sign in the separate local demo profile as lead")
    args = parser.parse_args()
    if not args.check:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", args.port))
    parent = ROOT / ".runtime"
    parent.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="beichen-", dir=parent))
    os.environ.update(
        LLM_PROVIDER="none",
        EMBEDDING_PROVIDER="fake",
        SKILL_EMBEDDING_PROVIDER="fake",
        EMBEDDING_CACHE_PATH=str(folder / "vectors.db"),
        STAGE_CONSOLIDATION_AUTO="0",
        SUPERCODER_SKILL_SUITES=str(folder / "suites.json"),
        HF_HUB_OFFLINE="1",
    )
    print(folder, flush=True)
    app = preview.run.team(folder)
    import db

    assert Path(db.DB_PATH).resolve() == folder / "platform.db"
    logins = {}
    report = seed(app, folder, logins)
    with db._cursor() as c:
        counts = {
            "accounts": "users",
            "shared_spaces": "kb_spaces where kind='shared'",
            "all_projects": "managed_projects",
            "contexts": "kb_contexts",
            "all_docs": "kb_items where kind='doc'",
            "all_wiki": "kb_items where kind='wiki'",
            "published_versions": "desk_skill_versions",
            "listed_skills": "desk_skills where listed>0 and resource_kind='skill'",
            "approved": "market_reviews where state='approved'",
            "pending": "market_reviews where state='pending'",
            "assessments": "skill_assessments",
            "trials": "skill_trials",
        }
        report.update(
            {
                label: c.execute("select count(*) from " + source).fetchone()[0]
                for label, source in counts.items()
            }
        )
        report["published_by_kind"] = dict(
            c.execute(
                "select resource_kind,count(*) from desk_skills where current>0 group by resource_kind"
            )
        )
        assert (
            report["assessments"] == 10
            and report["references"] == 3
            and report["trials"] == 2
        )
    print(report, flush=True)
    (folder / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    if args.check:
        return
    url = f"http://127.0.0.1:{args.port}/"
    if args.harness:
        sys.path.insert(0, str(ROOT / "mcp_server"))
        from device_store import save_device

        login = TestClient(app).post(
            "/auth/login",
            json=dict(username="lead", password=logins["lead"], label="Harness / Beichen demo"),
        )
        login.raise_for_status()
        identity = Path.home() / ".dsh" / f"beichen-{args.port}-identity.json"
        save_device(identity, url, dict(login.json(), username="lead"), False)
    print(url, flush=True)
    if sys.stdout.isatty():
        for name in ("lead", "dev", "market", "tester", "intern"):
            print(name, logins[name], flush=True)
    if args.open:
        import subprocess
        import shutil

        browser = subprocess.Popen(
            [
                os.environ.get("SHOWCASE_BROWSER_PYTHON")
                or shutil.which("python")
                or sys.executable,
                "-X",
                "utf8",
                str(ROOT / "demo-materials" / "showcase_browser.py"),
                url,
                str(folder / "summary.json"),
            ],
            stdin=subprocess.PIPE,
            text=True,
            encoding="utf8",
        )
        browser.stdin.write(
            json.dumps({k: logins[k] for k in ("lead", "market", "tester")}) + "\n"
        )
        browser.stdin.close()
    uvicorn.run(app, host="127.0.0.1", port=args.port, lifespan="off", access_log=False)


if __name__ == "__main__":
    main()
