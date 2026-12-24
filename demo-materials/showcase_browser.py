"""Log into fresh demo accounts using the normal login screen in a temporary Edge context."""

import json
from pathlib import Path
import sys
import time
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright


def main():
    url = sys.argv[1]
    if urlparse(url).hostname != "127.0.0.1":
        raise ValueError("仅允许本机演示地址")
    passwords = json.loads(sys.stdin.readline())
    data = json.loads(Path(sys.argv[2]).read_text(encoding="utf8"))
    output = Path(__file__).resolve().parents[1] / "output" / "playwright" / "beichen"
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge", headless=False, args=["--start-maximized"]
        )
        context = browser.new_context(no_viewport=True, locale="zh-CN")
        errors = []
        tabs = {}
        for name in ("market", "tester", "lead"):
            page = tabs[name] = context.new_page()
            page.set_default_timeout(10000)
            page.on("pageerror", lambda error: errors.append(str(error)[:150]))
            for _ in range(30):
                try:
                    page.goto(url)
                    break
                except Exception:
                    time.sleep(0.4)
            page.locator('[name="username"]').fill(name)
            page.locator('[name="password"]').fill(passwords.pop(name))
            page.get_by_role("button", name="登录", exact=True).click()
            page.get_by_text("登录工作台", exact=True).wait_for(state="hidden")
            page.get_by_text("工作台", exact=True).first.wait_for()
        root = "space/" + data["team"] + "/"
        paths = [
            ("market", "reviews/market", "市场审核", "admin"),
            ("tester", "environments", "防超卖专项", "tester"),
            ("lead", "lib/" + data["library"] + "/graph", "库存一致性手册", "graph"),
            ("lead", "lib/" + data["library"] + "/wiki", "BC-317", "wiki"),
            ("lead", "market", "资源市场", "market"),
            ("lead", root + "skills", "reserve-inventory", "skills"),
            ("lead", root + "quality/datasets", "BC-317", "dataset"),
            ("lead", root + "quality", "质量", "quality"),
            ("lead", root + "overview", "北辰仓配", "overview"),
        ]
        for who, route, expected, label in paths:
            page = tabs[who]
            page.bring_to_front()
            page.goto(url + "#" + route)
            page.wait_for_timeout(850)
            text = page.locator("body").inner_text()
            if expected not in text:
                errors.append(label + " 页面缺少 " + expected + " " + text[-150:])
            page.screenshot(path=str(output / (label + ".png")))
            print(label, expected in text, flush=True)
        print("Browser verification", errors, flush=True)
        while browser.is_connected() and context.pages:
            try:
                context.pages[-1].wait_for_timeout(1500)
            except Exception:
                if not browser.is_connected():
                    break


if __name__ == "__main__":
    main()
