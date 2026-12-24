"""Chrome acceptance of shared space experiments."""

from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from space_lab_model import provider
from space_lab_flow import ROOT, setup, seed, releases


def check(folder):
    client, auth, call, url = setup(folder)
    seed()
    releases(call, url)
    client.headers["Authorization"] = "Bearer " + auth["lead"]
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
        page.goto("http://testserver/#space/" + url.split("/")[2] + "/evolution")

        def click(label):
            page.get_by_role("button", name=label, exact=True).click()

        click("学习设置")
        page.get_by_label("团队轨迹蒸馏").check()
        page.get_by_label("技能持续演化").check()
        click("保存学习设置")
        page.on("dialog", lambda dialog: dialog.accept())
        click("开启模型蒸馏")
        page.get_by_role("button", name="关闭模型蒸馏").wait_for()
        click("我的贡献")
        click("授权此空间")
        click("预览分段")
        click("合并下一段")
        page.get_by_label("意图", exact=True).fill("缓存刷新")
        page.get_by_label("方法", exact=True).fill("检查失效时间")
        page.get_by_label("允许模型蒸馏本次贡献").check()
        page.get_by_role("button", name="确认并贡献").scroll_into_view_if_needed()
        page.screenshot(
            path=screenshots / "desktop-lab-preview.png", animations="disabled"
        )
        click("确认并贡献")
        page.get_by_text("校正贡献").wait_for()
        click("团队贡献池")
        click("定向蒸馏")
        page.get_by_text("方法摘要 · 缓存刷新").wait_for()
        page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
        page.screenshot(
            path=screenshots / "desktop-lab-pool.png", animations="disabled"
        )
        click("预览模型输入")
        page.get_by_text("E1 · 缓存刷新 · 通过", exact=True).wait_for()
        click("确认发送并生成草稿")
        page.locator(".lab-document").wait_for()
        assert "name: cache-refresh" in page.locator(".lab-document").inner_text()
        page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
        page.screenshot(
            path=screenshots / "desktop-lab-draft.png", animations="disabled"
        )
        page.reload()
        click("团队贡献池")
        click("查看草稿")
        with page.expect_download() as download:
            click("下载 SKILL.md")
        assert download.value.suggested_filename == "SKILL.md"
        assert (
            download.value.path().read_text(encoding="utf8")
            == page.locator(".lab-document").text_content()
        )
        click("删除草稿")
        page.get_by_role("button", name="查看草稿").wait_for(state="detached")
        click("质量档案")
        page.get_by_label("对照技能").select_option(label="cache-sync")
        page.get_by_text("实测结果未知").first.wait_for()
        page.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
        page.screenshot(
            path=screenshots / "desktop-lab-quality.png", animations="disabled"
        )
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".space-lab").wait_for(state="detached")
        assert page.get_by_text("智能演化 · LAB").count() == 0
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, provider() as calls:
        check(Path(tmp))
        assert len(calls) == 1
