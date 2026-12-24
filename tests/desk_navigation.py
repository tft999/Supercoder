"""Offline UI smoke test. Build web first. Requires Playwright and Chrome."""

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
    run.add_user("dev", password="local-test-only")
    run.add_user("ops", role="admin", password="local-test-only")
    tokens = {
        name: "Bearer " + run.db.issue_api_token(name)["token"]
        for name in ("dev", "ops")
    }
    client.headers["Authorization"] = tokens["ops"]
    invited = client.post("/desk/spaces", json={"name": "质量保障组"}).json()["id"]
    assert client.post(
        f"/desk/spaces/{invited}/invite", json={"username": "dev"}
    ).is_success
    client.headers["Authorization"] = tokens["dev"]

    def post(path, **data):
        response = client.post("/desk" + path, json=data)
        assert response.is_success, response.text
        return response.json()

    desk = client.get("/desk").json()
    book = next(
        b
        for b in desk["books"]
        if b["kind"] == "personal" and b["options"]["category"] == "document"
    )
    team = post("/spaces", name="支付研发组")["id"]
    projects = [
        post(
            f"/spaces/{team}/projects",
            name=name,
            manager="dev",
            phase="开发",
            status="进行中",
        )["project_id"]
        for name in ("支付接口", "账单核对")
    ]
    post(
        "/" + book["id"] + "/documents",
        title="支付接口联调清单",
        body="联调先确认测试环境。",
    )
    env = post("/contexts", name="支付系统开发", libraries=[book["id"]], search=True)[
        "id"
    ]
    empty = post("/contexts", name="独立测试", libraries=[], activate=False)["id"]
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
        page.goto("http://testserver/")
        page.locator(".wb-project").wait_for()
        page.get_by_text("支付接口联调清单", exact=True).first.wait_for()
        page.locator(".op-refresh").wait_for(state="hidden")
        page.screenshot(path=screenshots / "workbench.png")
        assert not page.locator('a[href="#admin"]').count()
        assert page.get_by_text("空间邀请与申请 · 1").count() == 1
        page.get_by_role("searchbox").fill("联调")
        page.get_by_role("searchbox").press("Enter")
        page.locator(".hit").first.wait_for()
        page.get_by_label("切换网页默认环境").select_option(empty)
        page.get_by_text("此环境尚未启用知识库", exact=False).wait_for()
        assert not page.locator(".hit").count()
        page.get_by_label("切换网页默认环境").select_option(env)
        page.get_by_role("searchbox").wait_for()
        assert not page.get_by_role("searchbox").input_value()
        page.get_by_text("切换到全局搜索").click()
        page.get_by_text("检索范围 · 所有可访问的知识库").wait_for()
        page.go_back()
        page.locator(".wb-project").wait_for()

        def visit(path, selector):
            page.goto("http://testserver/#" + path)
            page.locator(selector).first.wait_for()
            page.locator(".op-refresh").wait_for(state="hidden")
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), path

        for legacy in ("projects", "contexts", "environments"):
            visit(legacy + "/" + env, "h1:text-is('支付系统开发')")
            visit(legacy, ".projecttile")
        desktop_only = "--desktop-only" in sys.argv
        if not desktop_only:
            page.set_viewport_size({"width": 390, "height": 844})
            visit("", ".wb-project")
            page.locator(".op-refresh").wait_for(state="hidden")
            page.get_by_text("支付接口联调清单", exact=True).first.wait_for()
            page.screenshot(path=screenshots / "workbench-mobile.png")
            menu = page.get_by_label("打开导航")
            menu.click()
            page.keyboard.press("Escape")
            assert menu.evaluate("el => document.activeElement === el")
            menu.click()
            page.get_by_role("link", name="我的空间").click()
            page.locator(".wb-personal").wait_for()
            page.screenshot(path=screenshots / "personal-mobile.png")
            assert not page.locator("dialog[open]").count()
        for path, selector in [
            ("personal/mine", ".wb-personal"),
            ("todo", "h1:text-is('待办')"),
            ("environments", ".projecttile"),
            ("tools", "main h1"),
            ("spaces", "main h1"),
            ("market", "main h1"),
        ]:
            visit(path, selector)
        visit("space/" + team + "/overview", "h2:has-text('空间项目')")
        if not desktop_only:
            page.screenshot(path=screenshots / "space-mobile.png")
        page.locator(f'a[href="#space/{team}/ipd/{projects[1]}"]').first.click()
        project_label = page.locator(
            ".sd-project-head h2" if desktop_only else ".ipd a[aria-current=page]"
        ).first
        project_label.filter(has_text="账单核对").wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.go_back()
        page.locator("h2:has-text('空间项目')").wait_for()
        visit(
            "space/" + team + "/ipd",
            ".sd-project" if desktop_only else "text=请选择要查看的项目。",
        )
        if desktop_only:
            assert page.locator(".sd-project").count() == 2
            assert not page.locator(".sd-project-head").count()
        visit("personal", ".wb-personal")
        page.get_by_role("link", name="工作成果").click()
        page.locator("h1:text-is('工作成果')").wait_for()
        page.locator(".back").first.click()
        page.locator(".wb-personal").wait_for()
        visit("todo", "h1:text-is('待办')")
        page.get_by_text("空间邀请与申请 · 1").click()
        page.get_by_text("接受邀请", exact=True).first.wait_for()
        visit("admin", "text=无权访问管理中心，返回工作台")
        client.headers["Authorization"] = tokens["ops"]
        page.set_viewport_size({"width": 1366, "height": 860})
        page.reload()
        page.locator("aside a[href='#admin']").wait_for()
        page.locator("h1:text-is('企业管理')").wait_for()
        assert not errors, errors
        browser.close()
        print("PASS desk navigation, search isolation and aliases")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
        check(Path(root))
