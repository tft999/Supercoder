"""Desktop review queues and role isolation. Build web first. Requires Playwright and Chrome."""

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
    users = ("lin", "chen", "mei", "ops", "yan")
    for username in users:
        run.add_user(
            username,
            role="admin" if username == "ops" else "user",
            password="local-test-only",
        )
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
    lid = post(root + "/libraries", name="支付接口规范")["id"]
    other = post("/spaces", name="质量保障组")["id"]
    post("/spaces/" + other + "/libraries", name="回归测试指南")
    post("/" + lid + "/share", team="质量保障组", enabled=True, permission="contribute")
    post(
        "/catalog/publish/" + lid,
        title="支付接入指南",
        description="联调使用",
        revision=0,
    )
    login("chen")
    rid = post(root + "/apply")["id"]
    login("mei")
    post("/spaces/" + other + "/apply")
    login("yan")
    post(root + "/apply")
    post("/spaces", name="独立项目")
    assert not client.get("/desk/review-center").json()["grants"]
    login("lin")
    path = "http://testserver/#reviews"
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
        page.on("dialog", lambda d: d.accept())

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        def shot(name):
            page.locator(".desk-saved").wait_for(state="hidden", timeout=6000)
            page.screenshot(path=str(screenshots / ("desktop-" + name + ".png")))

        page.goto(path)
        rows = page.locator(".rc-list article")
        rows.nth(2).wait_for()
        assert not page.get_by_role("link", name="市场审核").count()
        shot("reviews")
        page.get_by_label("筛选管理空间").select_option(team)
        assert rows.count() == 2
        page.get_by_label("搜索审核中心").fill("chen")
        assert rows.count() == 1
        click("批准加入")
        page.get_by_text("没有匹配的记录").wait_for()
        assert page.get_by_label("筛选管理空间").input_value() == team
        assert page.get_by_label("搜索审核中心").input_value() == "chen"
        page.get_by_label("搜索审核中心").fill("")
        assert not rows.filter(has_text="chen").count()
        assert (
            client.post("/desk/requests/" + rid, json={"accept": True}).status_code
            == 409
        )
        rows.filter(has_text="yan").get_by_text("拒绝").click()
        page.locator(".rc-list").get_by_text("yan").wait_for(state="hidden")
        page.goto(path + "/grants")
        rows.get_by_text("引用 · 可投稿").wait_for()
        shot("grants")
        page.get_by_text("管理授权", exact=True).click()
        page.get_by_text("撤销共享", exact=True).wait_for()
        page.goto(path + "/activity")
        rows.get_by_text("批准加入").wait_for()
        rows.get_by_text("拒绝加入").wait_for()
        rows.get_by_text("共享知识库").wait_for()
        page.goto(path + "/books")
        rows.filter(has_text="支付接口规范").get_by_text("查看维护").click()
        page.locator(".op-stats").first.wait_for()
        login("chen")
        assert client.get("/desk/review-center").status_code == 403
        page.goto(path)
        page.get_by_text("当前无法访问审核中心，返回待办").wait_for()
        assert not page.locator("aside a[href='#reviews']").count()
        login("ops")
        assert not client.get("/desk/review-center").json()["activity"]
        page.goto(path + "/market")
        page.locator(".mr-row").filter(has_text="支付接入指南").locator(
            "button"
        ).first.click()
        page.get_by_text("通过并上架", exact=True).wait_for()
        shot("market-review")
        click("通过并上架")
        page.get_by_text("暂无待审核资源", exact=True).wait_for()
        page.goto("http://testserver/#admin")
        page.locator(".op-card").filter(has_text="lin").get_by_text(
            "停用并交接"
        ).click()
        page.locator(".rc-impact").get_by_text("停用影响 · 需交接 2 个空间").wait_for()
        click("取消")
        click("审计记录")
        page.get_by_label("筛选操作类型").select_option(label="批准加入")
        page.get_by_placeholder("搜索账号、空间或操作").fill("批准加入")
        page.locator(".op-card").filter(has_text="chen").wait_for()
        assert not errors, errors
        browser.close()
        print(
            "PASS desktop reviews, role isolation, approvals, grants, maintenance, market and audit"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        check(Path(tmp))
