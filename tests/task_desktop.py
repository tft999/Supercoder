"""Exercise task delivery, evidence filters, historical versions and legacy read fallback in Chrome."""

from pathlib import Path
import tempfile
import everyday


def check(folder):
    client, releases = everyday.check(folder)
    shots = Path(__file__).resolve().parents[1] / "output" / "playwright"
    shots.mkdir(parents=True, exist_ok=True)
    legacy = False
    from src.app import mount_web

    mount_web()
    from playwright.sync_api import sync_playwright
    from urllib.parse import urlsplit

    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome")
        page = b.new_page(viewport=dict(width=1440, height=960))
        page.on("pageerror", lambda err: print(err))

        def route(r):
            u = urlsplit(r.request.url)
            assert u.hostname == "testserver"
            if legacy and u.path.endswith("/record"):
                r.fulfill(status=404, json={})
                return
            response = client.request(
                r.request.method,
                u.path + ("?" + u.query if u.query else ""),
                content=r.request.post_data,
            )
            r.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type", "application/json"),
            )

        page.route("**/*", route)
        page.add_init_script("sessionStorage.token='test'")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(6500)
        project, task = releases[1][0].split("/")[2:5:2]
        page.goto(f"http://testserver/?project={project}&task={task}")
        page.get_by_text("本任务测试过的版本").wait_for()
        page.get_by_text("本任务生成的技能").wait_for()
        page.locator(".task-summary").get_by_text("通过", exact=True).wait_for()
        page.screenshot(path=shots / "desktop-task.png")
        page.get_by_role("button", name="执行证据").click()
        page.get_by_label("证据类型").select_option("failed")
        trace = client.get(releases[1][0]).json()["trace"]
        failed = [i + 1 for i, e in enumerate(trace["events"]) if e.get("exit_code")]
        rows = page.locator(".task-filter ~ .row")
        assert (
            failed
            and [int(t.split(" · ")[0]) for t in rows.all_inner_texts()] == failed
        )
        page.locator(".task-filter").scroll_into_view_if_needed()
        page.screenshot(path=shots / "desktop-failed-tests.png")
        page.get_by_label("执行批次").select_option(index=1)
        page.get_by_text("重置筛选").click()
        assert rows.count() == len(trace["events"])
        page.locator(".task-filter").scroll_into_view_if_needed()
        page.screenshot(path=shots / "desktop-evidence.png")
        page.get_by_role("button", name="测试技能").click()
        page.locator("summary").filter(has_text="来源 Wiki").first.click()
        page.get_by_text("技能发布与复用").scroll_into_view_if_needed()
        page.get_by_text("技能发布与复用").locator("..").screenshot(
            path=shots / "desktop-task-skills.png"
        )
        page.get_by_role("button", name="引用时 r").first.click()
        page.locator(".wikiPaper h2").wait_for()
        page.goto(f"http://testserver/?project={project}&task={task}")
        page.get_by_role("button", name="查看市场版本 v1（历史）").click()
        page.locator(".versionRail").first.wait_for()
        opened = page.locator(".versionRail details[open] > summary").all_inner_texts()
        print(opened)
        assert len(opened) == 1 and opened[0].startswith("v1"), opened
        legacy = True
        page.goto(f"http://testserver/?project={project}&task={task}")
        page.get_by_text("执行时间线", exact=True).wait_for()
        assert not page.locator("#task-skills").count()
        assert not errors, errors
        b.close()
    print(
        "PASS desktop acceptance, original evidence indexes, Wiki and historic version links, old service"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        check(Path(folder))
