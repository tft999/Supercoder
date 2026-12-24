"""Run after building web. Requires playwright and Chrome. Uses a disposable database."""

import sys
import threading
import socket
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "demo-materials"))
import space_preview as preview


def check(root):
    os.environ["LLM_PROVIDER"] = "none"
    app = preview.run.team(root)
    accounts = {}
    with patch.object(
        preview, "print", side_effect=lambda msg, **kw: accounts.update([msg.split()])
    ):
        preview.seed(app)
    with socket.socket() as sock, sync_playwright() as pw:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        errors = []
        try:
            browser = pw.chromium.launch(channel="chrome")

            def login(user):
                page = browser.new_page(viewport={"width": 1360, "height": 830})
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("dialog", lambda d: d.accept())
                page.set_default_timeout(8000)
                page.goto(f"http://127.0.0.1:{port}/")
                page.locator("[name=username]").fill(user)
                page.locator("[name=password]").fill(accounts[user])
                page.get_by_text("登录", exact=True).click()
                page.locator('aside a[href="#todo"]').wait_for()
                return page

            p = login("lead")
            p.locator('a[href="#feedback"]').first.click()
            p.locator(".op-card a").first.click()

            def click(label):
                p.get_by_text(label, exact=True).click()

            click("知识健康")
            shots = Path(__file__).resolve().parents[1] / "output" / "playwright"
            shots.mkdir(parents=True, exist_ok=True)
            p.get_by_text("核对并修订 →", exact=True).wait_for()
            p.screenshot(path=shots / "desktop-health.png")
            click("核对并修订 →")
            editor = p.locator("form.panel textarea").last
            editor.fill(editor.input_value() + "\n幂等键保留至少 48 小时。[1]")
            click("确认发布")
            p.wait_for_url("**/#lib/*/wiki/*")
            click("知识健康")
            p.locator(".op-stats").wait_for()
            expect(p.get_by_text("核对并修订 →", exact=True)).to_have_count(0)
            click("处理反馈 →")
            p.get_by_text("查看全部反馈", exact=True).wait_for()
            p.get_by_placeholder("说明修订版本或处理结果").fill("已在 v2 增补时长")
            click("提交处理结果")
            p.get_by_text("已在 v2 增补时长", exact=True).wait_for()
            p = login("dev")
            expect(p.locator('a[href="#admin"]')).to_have_count(0)
            p.locator('a[href="#feedback"]').first.click()
            click("确认解决")
            p.get_by_text("这里暂时没有反馈。", exact=False).wait_for()
            p = login("market")
            p.locator('aside a[href="#admin"]').click()
            p.get_by_text("任务与备份", exact=True).wait_for()
            p.screenshot(path=shots / "desktop-admin.png")
            click("任务与备份")
            click("创建并校验备份")
            p.get_by_text("操作完成", exact=True).wait_for()
            assert not errors, errors
            browser.close()
            print("PASS scoped feedback, wiki revision, verification and admin backup")
        finally:
            server.should_exit = True
            thread.join(timeout=6)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
