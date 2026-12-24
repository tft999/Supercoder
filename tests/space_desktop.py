"""Desktop space and project navigation. Build web first. Requires Playwright and Chrome."""

import os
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
        assert not errors, errors
        browser.close()
        print(
            "PASS desktop spaces, roles, filtering, environment isolation, recommendation origins and handover preview"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        check(Path(tmp))
