"""Desktop library editing, evidence and permissions. Build web first. Requires Playwright and Chrome."""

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
    lid = post(root + "/libraries", name="支付接口规范")["id"]
    base = "/" + lid
    doc = post(
        base + "/documents",
        title="退款回调规范",
        body="## 回调处理\n\n核对退款单号。\n失败后等待 30 秒再试。",
    )["id"]
    topic = dict(
        title="退款重试流程", refs=[doc], body="核对退款单号，失败后等待 30 秒再试。[1]"
    )
    wiki = post(base + "/pages", **topic)["id"]
    for name, role in [("chen", "member"), ("mei", "viewer")]:
        invitation = post(root + "/invite", username=name, role=role)
        login(name)
        post("/requests/" + invitation["id"], accept=True)
        login("lin")
    path = "http://testserver/#lib/" + lid + "/"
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
            page.screenshot(path=str(screenshots / ("desktop-" + name + ".png")))

        page.goto(path + "doc/" + doc)
        click("修订正文")
        field = page.get_by_label("Markdown 正文")
        draft = "## 回调处理\n\n核对退款单号。\n失败后等待 60 秒再试。"
        field.fill(draft)
        page.locator(".rt-preview h2").wait_for()
        click("查看改动")
        page.locator(".rt-preview [data-op=add]").wait_for()
        shot("edit")
        post(base + "/revise/" + doc, version=1, body="失败后等待 45 秒再试。")
        click("保存新版本")
        click("保留草稿，以 v2 为对比基准")
        assert field.input_value() == draft
        click("保存新版本")
        click("版本历史 · 2")
        page.locator(".rt-versions [data-op=add]").wait_for()
        shot("history")
        click("关闭面板")
        page.goto(path + "wiki/" + wiki)
        page.locator(".rd-source button").wait_for()
        shot("reader")
        page.locator(".rd-source button").click()
        click("对比全文 · v1 → v3")
        page.locator(".rd-preview [data-op=add]").wait_for()
        page.keyboard.press("Escape")
        page.get_by_role("link", name="修订", exact=True).click()
        field.fill("重试间隔已改为一分钟。[1]")
        post(base + "/revise/" + doc, version=3, body=draft + "\n记录每次重试。")
        with page.expect_response("**/pages") as response:
            click("确认发布")
        assert response.value.status == 409
        click("重新核对来源")
        click("已核对，使用这些版本")
        assert field.input_value() == "重试间隔已改为一分钟。[1]"
        click("确认发布")
        page.wait_for_url(path + "wiki/" + wiki)
        click("版本历史 · 1")
        page.get_by_text("引用 v1 · 当前 v4", exact=False).wait_for()
        click("恢复 v1 为新版本")
        click("版本历史 · 2")
        assert (
            client.get("/desk" + base + "/read/" + wiki).json()["body"] == topic["body"]
        )
        click("关闭面板")
        page.goto(path + "doc/" + doc)
        page.get_by_role("link", name="创建 Wiki").click()
        page.get_by_placeholder("主题名称").fill("回调联调清单")
        assert page.locator(".checks input:checked").count() == 1
        field.fill("核对退款单号。[1]")
        click("确认发布")
        page.wait_for_url(path + "wiki/*")
        page.locator("article").filter(has_text="回调联调清单").wait_for()
        login("chen")
        private = next(
            b["id"]
            for b in client.get("/desk").json()["books"]
            if b["kind"] == "personal" and b["options"]["category"] == "document"
        )
        note = post("/" + private + "/documents", title="联调记录", body="测试通过")[
            "id"
        ]
        assert (
            client.post(
                "/desk/" + private + "/contribute/" + note,
                json=dict(library=lid, version=2),
            ).status_code
            == 409
        )
        url = "http://testserver/#lib/" + private + "/doc/" + note
        page.goto(url)
        click("贡献到共享空间")
        click("贡献副本")
        page.wait_for_url(path + "doc/*")
        page.goto(url)
        click("贡献到共享空间")
        page.locator(".rt-contribute a").filter(has_text="查看副本").wait_for()
        post(root + "/member", username="chen", role="remove")
        assert (
            client.get("/desk/" + private + "/read/" + note).json()["contributions"]
            == []
        )
        login("mei")
        assert client.get("/desk/" + private + "/read/" + note).status_code in (
            403,
            404,
        )
        page.goto(path + "doc/" + doc)
        click("版本历史 · 3")
        assert not page.get_by_text("修订正文", exact=True).count()
        assert not page.get_by_text("为新版本", exact=False).count()
        assert not errors, errors
        browser.close()
        print(
            "PASS desktop reader, concurrent edits, evidence, restore, contribution and viewer permissions"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        check(Path(tmp))
