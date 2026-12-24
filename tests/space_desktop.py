"""Desktop space and project navigation. Build web first. Requires Playwright and Chrome."""

import os
import json
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(folder):
    sys.path.insert(0, str(ROOT))
    os.environ.update(LLM_PROVIDER="none", EMBEDDING_PROVIDER="fake")
    import run

    client = TestClient(run.team(folder))
    users = ("lin", "chen", "mei")
    for username in users:
        run.add_user(username, password="local-test-only")
    tokens = {u: "Bearer " + run.db.issue_api_token(u)["token"] for u in users}

    def login(name):
        client.headers["Authorization"] = tokens[name]

    def post(path, **data):
        response = client.post("/desk" + path, json=data)
        assert response.is_success, response.text
        return response.json()

    login("lin")
    team = post("/spaces", name="支付研发组")["id"]
    root = "/spaces/" + team
    other = post("/spaces", name="质量保障组")["id"]
    shared = post(f"/spaces/{other}/libraries", name="回归测试指南")["id"]
    post("/" + shared + "/share", team="支付研发组", enabled=True)
    local = post(root + "/libraries", name="支付接口规范")["id"]
    post(
        "/" + local + "/documents",
        title="异步通知与退款状态",
        body="确认通知的先后顺序。",
    )
    for name, role in [("chen", "member"), ("mei", "viewer")]:
        invitation = post(root + "/invite", username=name, role=role)
        login(name)
        post("/requests/" + invitation["id"], accept=True)
        login("lin")
    sid = post(
        "/skills/create/" + team,
        kind="skill",
        content='---\nname: offer-docx\ndescription: 录用函检查\n---\n核对状态\n```json\n{"operations":["join_runs"]}\n```',
        submit=True,
    )["id"]
    post("/skills/" + sid + "/action", action="publish", revision=1)
    post(
        "/skills/" + sid + "/draft",
        revision=2,
        submit=True,
        content='---\nname: offer-docx\ndescription: 录用函检查\n---\n核对状态\n```json\n{"operations":["join_runs","replace_all"]}\n```',
    )
    post("/skills/" + sid + "/action", action="publish", revision=3)
    post("/quality", kind="skill", resource=sid, version=2, category="helpful")
    projects = []
    for name, manager, phase, status, stack in [
        ("支付网关升级", "chen", "开发", "进行中", "Go"),
        ("跨境账单核对", "lin", "验证", "暂停", "Python"),
        ("退款流程优化", "lin", "概念", "筹备", "Java"),
    ]:
        r = post(
            root + "/projects",
            name=name,
            manager=manager,
            phase=phase,
            status=status,
            stack=stack,
            goal="统一异步通知，支持幂等重试。",
        )
        projects.append(r["project_id"])
    pid = projects[0]
    post(root + "/ipd/picks?project_id=" + pid, revision=1, resources=[local, shared])
    env = post(
        "/contexts",
        name="网关联调环境",
        space=team,
        project_id=pid,
        libraries=[local],
        search=True,
    )["id"]
    post(
        "/contexts",
        name="预发布自测",
        space=team,
        project_id=pid,
        libraries=[local],
        activate=False,
    )
    path = "http://testserver/#space/" + team + "/"
    screenshots = ROOT / "output" / "playwright"
    screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1366, "height": 860})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        def route(r):
            u = urlsplit(r.request.url)
            assert u.hostname == "testserver"
            response = client.request(
                r.request.method,
                u.path + ("?" + u.query if u.query else ""),
                content=r.request.post_data,
                headers={"Content-Type": "application/json"},
            )
            r.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type", "application/json"),
            )

        page.route("**/*", route)
        page.add_init_script("sessionStorage.token='local-test'")
        page.goto(path + "evolution")
        page.locator('.wb-nav a[aria-current="page"][href$="/overview"]').wait_for()
        assert not page.locator('.wb-nav a[href$="/evolution"]').count()
        page.goto("http://testserver/#spaces")
        page.get_by_label("搜索共享空间").fill("网关")
        assert page.locator(".sd-joined a.item").count() == 1
        page.locator(".sd-joined a.item").click()
        page.get_by_text("异步通知与退款状态").first.wait_for()
        page.screenshot(path=screenshots / "desktop-space.png", full_page=True)
        search = page.get_by_label("搜索空间项目")
        search.fill("chen")
        assert page.locator(".sd-project").count() == 1
        page.get_by_label("筛选项目状态").select_option("暂停")
        page.get_by_text("清除筛选").click()
        assert page.locator(".sd-project").count() == 3
        search.fill("网关")
        page.locator(".sd-project").click()
        page.locator(".sd-project-head").wait_for()
        assert page.locator(".sd-facts a[href^='#environments/']").count() == 2
        assert (
            page.locator(".sd-facts a[href='#environments/" + env + "']").count() == 1
        )
        page.locator(".ipd-row").filter(has_text="引用自 质量保障组").wait_for()
        page.locator(".ipd-row").filter(has_text="本空间").wait_for()
        page.screenshot(path=screenshots / "desktop-project.png", full_page=True)
        page.get_by_label("切换空间项目").select_option(projects[1])
        page.locator(".sd-project-head h2").filter(has_text="跨境账单核对").wait_for()
        assert not page.locator(".sd-facts a[href^='#environments/']").count()
        page.go_back()
        page.locator(".sd-project-head h2").filter(has_text="支付网关升级").wait_for()
        page.get_by_text("← 全部空间项目").click()
        search.wait_for()
        assert search.input_value() == "网关"
        page.locator(".wb-nav a").filter(has_text="成员与权限").click()
        page.get_by_label("搜索空间成员").fill("网关")
        selector = page.get_by_label("chen 的角色")
        prompts = []

        def dismiss(dialog):
            prompts.append(dialog.message)
            dialog.dismiss()

        page.once("dialog", dismiss)
        selector.select_option("viewer")
        assert "支付网关升级" in prompts[0] and "跨境账单核对" not in prompts[0]
        assert selector.input_value() == "member"
        login("chen")
        page.goto(path + "ipd/" + pid)
        page.reload()
        page.get_by_text("调整阶段", exact=True).wait_for()
        assert not page.get_by_text("新建项目", exact=True).count()
        login("mei")
        page.reload()
        page.locator(".sd-project-head").wait_for()
        assert not page.get_by_text("调整阶段", exact=True).count()
        assert not page.get_by_text("项目设置与阶段调整").count()
        page.goto(path + "overview")
        search.wait_for()
        assert not page.get_by_text("新建项目", exact=True).count()
        assert not page.get_by_text("发布与审批").count()
        login("lin")
        page.goto(path + "members")
        page.reload()
        page.get_by_label("搜索空间成员").fill("支付网关")
        selector.wait_for()
        page.screenshot(path=screenshots / "desktop-members.png")
        page.once("dialog", lambda d: d.accept())
        with page.expect_response(
            lambda r: r.url.endswith("/member") and r.request.method == "POST"
        ) as response:
            selector.select_option("viewer")
        assert response.value.ok
        after = client.get("/desk" + root + "/projects").json()["projects"]
        assert next(p for p in after if p["id"] == pid)["manager"] == "lin"
        assert next(p for p in after if p["id"] == projects[1])["revision"] == 1
        page.goto(path + "skills")
        page.locator(".sg-card").filter(has_text="offer-docx").click()
        page.get_by_role("button", name="版本与记录").click()
        page.locator(".sg-version-feedback").filter(
            has_text="当前版本 · 反馈次数 · 有帮助 1"
        ).wait_for()
        page.locator(".sg-version summary").first.click()
        page.get_by_role("button", name="查看质量评估").click()
        page.get_by_role("button", name="设置评估契约").click()
        page.get_by_label("检查文本 1").fill("核对状态")
        page.get_by_role("button", name="冻结契约 r1").click()
        page.get_by_text("待检查", exact=True).wait_for()
        page.get_by_role("button", name="运行内容检查").click()
        page.get_by_text("内容检查通过", exact=True).wait_for()
        page.get_by_text("首次匹配在第 5 行", exact=False).wait_for()
        page.get_by_role("button", name="修订契约").click()
        page.get_by_label("检查条件 1").select_option("excludes")
        page.get_by_role("button", name="冻结契约 r2").click()
        page.get_by_text("待检查", exact=True).wait_for()
        page.get_by_role("button", name="运行内容检查").click()
        page.get_by_text("内容检查未通过", exact=True).wait_for()
        page.get_by_role("region", name="v2 质量评估").screenshot(
            path=screenshots / "desktop-skill-assessment.png"
        )
        page.get_by_role("button", name="查看评测计划").click()
        page.get_by_text("固定 10 项", exact=False).wait_for()
        page.get_by_role("button", name="确认并运行对照").click()
        page.get_by_text("有新增通过", exact=True).wait_for(timeout=30000)
        page.get_by_text("逐项证据 · 10 项").click()
        assert page.locator(".st-record tbody tr").count() == 10
        page.get_by_text("同段重复字段", exact=True).wait_for()
        page.set_viewport_size({"width": 1366, "height": 1800})
        page.locator(".st-trials").evaluate("el => el.scrollIntoView({block:'center'})")
        page.locator(".st-trials").screenshot(
            path=screenshots / "desktop-skill-trials.png"
        )
        page.set_viewport_size({"width": 1366, "height": 920})
        page.get_by_role("button", name="查看质量报告").click()
        report = page.get_by_role("region", name="版本治理 v2")
        report.get_by_text("建议退回", exact=True).wait_for()
        report.get_by_text("任务效果 · 有新增通过", exact=True).wait_for()
        page.locator(".sg-version > summary").last.click()
        page.get_by_role("button", name="查看恢复影响").click()
        impact = page.get_by_role("region", name="版本治理 v1")
        impact.get_by_text("恢复影响预览", exact=True).wait_for()
        assert "发布 v3" in impact.inner_text()
        impact.screenshot(path=screenshots / "desktop-restore-impact.png")
        post(
            "/skills/" + sid + "/draft",
            revision=4,
            submit=True,
            content='---\nname: offer-docx\ndescription: 录用函检查\n---\n核对状态\n```json\n{"operations":["join_runs"]}\n```',
        )
        page.reload()
        page.locator(".sg-card").filter(has_text="offer-docx").click()
        review = page.get_by_role("region", name="发布前质量报告")
        review.get_by_text("建议退回", exact=True).wait_for()
        assert page.get_by_role("button", name="审核发布", exact=True).is_enabled()
        review.get_by_role("button", name="查看评测计划").click()
        review.get_by_role("button", name="确认并运行对照").click()
        review.get_by_text("任务效果 · 发现退化", exact=True).wait_for(timeout=30000)
        review.get_by_text("原有能力退化 1 项", exact=True).wait_for()
        page.set_viewport_size({"width": 1366, "height": 1800})
        review.evaluate("el => el.scrollIntoView({block:'center'})")
        review.screenshot(path=screenshots / "desktop-skill-review.png")
        agent = post(
            "/skills/create/" + team,
            kind="agent",
            submit=True,
            content=json.dumps(
                dict(
                    name="录用函复核助手",
                    description="文档检查",
                    role="复核员",
                    instructions="核对模板",
                    tags=[],
                    phases=[],
                    references=[sid],
                )
            ),
        )["id"]
        post("/skills/" + agent + "/action", action="publish", revision=1)
        post(
            "/assistants/space/" + team,
            action="recommend",
            resource=agent,
            version=1,
            phase="开发",
            project_id=pid,
        )
        page.set_viewport_size({"width": 1440, "height": 1080})
        page.goto(path + "quality")
        page.locator(".qc-stats button").filter(has_text="发现退化").click()
        page.get_by_role("button", name="趋势与治理").click()
        page.locator(".qc-path").filter(has_text="录用函复核助手").wait_for()
        assert "支付网关升级" in page.locator(".qc-path").inner_text()
        assert page.locator(".qc-trend").count() == 2
        page.get_by_label("治理任务说明").fill("复核重复字段替换，补充独立样本。")
        page.screenshot(path=screenshots / "desktop-quality-center.png", full_page=True)
        page.get_by_role("button", name="确认指派").click()
        page.get_by_label("处理结果", exact=True).wait_for()
        page.goto("http://testserver/#todo")
        page.get_by_role(
            "link", name="支付研发组 · 处理治理任务 · offer-docx v2"
        ).click()
        page.get_by_role("button", name="offer-docx · v2").click()
        page.locator(".sg-version[open] > summary").filter(has_text="v2").wait_for()
        page.get_by_role("dialog").get_by_role(
            "button", name="关闭", exact=True
        ).click()
        page.get_by_label("处理结果", exact=True).fill("已核实退化，待修订后重新测试。")
        page.get_by_role("button", name="提交复核").click()
        page.get_by_role("button", name="确认完成").wait_for()
        page.goto("http://testserver/#reviews")
        page.get_by_label("搜索审核中心").fill("offer-docx")
        page.get_by_role("link", name="复核结果").wait_for()
        page.get_by_label("搜索审核中心").blur()
        page.screenshot(
            path=screenshots / "desktop-quality-review-inbox.png", full_page=True
        )
        page.get_by_role("link", name="复核结果").click()
        page.get_by_role("button", name="确认完成").click()
        page.locator(".qc-tag").filter(has_text="已完成").wait_for()
        page.locator(".qc-stats button").filter(has_text="发现退化").click()
        page.locator(".qc-name").click()
        page.get_by_role("region", name="发布前质量报告").wait_for()
        page.goto("http://testserver/#todo")
        page.get_by_role("link", name="支付研发组 · 1 项能力待审核").click()
        page.locator(".sg-card").filter(has_text="offer-docx").wait_for()
        assert page.locator(".sg-card").count() == 1
        page.goto("http://testserver/#reviews")
        page.get_by_role("button", name="审核版本").click()
        page.get_by_role("region", name="发布前质量报告").get_by_text(
            "建议退回", exact=True
        ).wait_for()
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="审核发布", exact=True).click()
        page.get_by_role("dialog").wait_for(state="hidden")
        assert not page.get_by_role("button", name="审核版本").count()
        assert not page.get_by_role("link", name="复核结果").count()
        assert client.get("/desk/skills?sid=" + sid).json()["version"] == 3
        # A stale review queue must not open a withdrawn submission.
        released = client.get("/desk/skills?team=" + team + "&sid=" + sid).json()
        post(
            "/skills/" + sid + "/draft",
            revision=released["revision"],
            submit=True,
            content=released["content"] + " 补充说明",
        )
        page.reload()
        page.get_by_role("button", name="审核版本").wait_for()
        post(
            "/skills/" + sid + "/action",
            action="withdraw",
            revision=released["revision"] + 1,
        )
        page.get_by_role("button", name="审核版本").click()
        page.get_by_text("送审版本已变化，请刷新审核中心后重试。").wait_for()
        assert not page.get_by_role("dialog").count()
        assert not errors, errors
        browser.close()
        print(
            "PASS desktop spaces, roles, filtering, environment isolation, recommendation origins and handover preview"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        check(Path(tmp))
