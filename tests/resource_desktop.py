"""Desktop-only checks for market and directory, using a temporary database and local Chrome."""

from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check_environment(page, call, screenshots, env, other, lid, rid, agent):
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def tab(name):
        page.get_by_role("link", name=name, exact=True).click()

    def runtime():
        return call("lead", "/assistants/runtime", dict(project=env))

    def shot(name):
        page.locator(".desk-saved").wait_for(state="hidden", timeout=6000)
        page.screenshot(path=screenshots / ("desktop-environment-" + name + ".png"))

    endpoint = f"/environments/{env}/resources"
    page.goto("http://testserver/#environments")
    page.get_by_label("搜索工作环境").fill("内部机密库")
    assert page.locator(".projecttile").count() == 1
    page.locator(".projecttile").click()
    switch = page.get_by_label("查看环境", exact=True)
    switch.select_option(other)
    page.get_by_role("heading", name="独立验证").wait_for()
    assert next(c["id"] for c in call("lead")["contexts"] if c["active"]) == env
    switch.select_option(env)
    page.get_by_role("heading", name="支付服务").wait_for()
    click("编辑工作环境")
    page.get_by_label("筛选知识库").fill("无匹配条目")
    click("保存工作环境")
    tab("默认助手")
    assert call("lead", endpoint)["knowledge"][0]["id"] == lid
    page.get_by_label("默认工作助手").select_option(agent["id"])
    page.locator(".ec-deps").get_by_text("接口评审指南", exact=False).wait_for()
    click("保存默认助手")
    page.get_by_text("已保存，DSH 下轮生效").wait_for()
    shot("assistant")
    tab("环境能力")
    click("配置更多能力")
    page.get_by_label("筛选能力类型").select_option("prompt")
    click("固定 v2")
    page.get_by_text("依赖不可用时将回退到通用助手。").wait_for()
    assert runtime()["active"]["id"] == agent["id"]
    shot("impact")
    click("取消")
    assert page.evaluate("document.activeElement.textContent.trim()") == "固定 v2"
    click("本环境关闭")
    click("确认变更")
    page.locator(".env-choice").filter(has_text="本环境已关闭").wait_for()
    page.get_by_text("已更新当前环境的能力配置").wait_for()
    click("关闭操作提示")
    assert runtime()["unavailable"]
    assert not any(
        r["override"] is not None
        for r in call("lead", f"/environments/{other}/resources")["resources"]
    )
    shot("resources")
    click("恢复继承")
    click("确认变更")
    page.locator(".env-choice").filter(has_text="本环境已关闭").wait_for(state="hidden")
    assert runtime()["active"]["id"] == agent["id"]
    item = next(
        r for r in call("lead", endpoint)["resources"] if r["resource_id"] == rid
    )
    choice = dict(
        resource_id=rid, mode="pin", version=2, expected=None, revision=item["revision"]
    )
    impact = call("lead", endpoint + "/preview", choice)
    call("dev", endpoint + "/preview", choice, 403)
    call("lead", "/assistants/default", dict(project=env, agent="", version=0))
    call("lead", endpoint, dict(**choice, impact=impact), 409)
    assert (
        next(r for r in call("lead", endpoint)["resources"] if r["resource_id"] == rid)[
            "override"
        ]
        is None
    )


def check(folder):
    import run
    import db

    client = TestClient(run.team(folder))
    auth = {}
    for u in ("lead", "dev", "admin"):
        run.add_user(
            u, role="admin" if u == "admin" else "user", password="offline-test"
        )
        auth[u] = {"Authorization": "Bearer " + db.issue_api_token(u)["token"]}

    def call(u, path="", body=None, status=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            json=body,
            headers=auth[u],
        )
        assert r.status_code == status, (path, r.status_code, r.text[:180])
        return r.json()

    def approve(x):
        call("admin", "/market/review/" + x["review"], dict(action="approve"))

    call("dev")
    call("lead")
    team = call("lead", "/spaces", dict(name="研发"))["id"]
    root = "/spaces/" + team
    lid = call("lead", root + "/libraries", dict(name="内部机密库"))["id"]
    approve(
        call(
            "lead",
            "/catalog/publish/" + lid,
            dict(
                title="支付接入手册",
                description="支付接入规范、联调流程与常见异常处理。",
                revision=0,
            ),
        )
    )

    def draft(desc):
        return dict(
            kind="prompt",
            content=json.dumps(
                dict(
                    name="接口评审指南",
                    description=desc,
                    template="模板私有字段",
                    phases=[],
                    tags=[],
                )
            ),
            submit=True,
        )

    result = call(
        "lead",
        "/skills/create/" + team,
        dict(
            draft("为接口评审整理关键风险、验收条件和回归建议。"),
            template_release="builtin_policy@1",
        ),
    )
    sid = result["id"]
    action = "/skills/" + sid + "/action"
    rid = result["resource_id"]
    call("lead", action, dict(action="publish", revision=1))
    approve(call("lead", action, dict(action="list", revision=2)))
    agent = call(
        "lead",
        "/skills/create/" + team,
        dict(
            kind="agent",
            submit=True,
            content=json.dumps(
                dict(
                    name="接口评审助手",
                    description="核对接口约定",
                    role="评审员",
                    instructions="先检查兼容性",
                    references=[sid, lid],
                    tags=[],
                    phases=[],
                )
            ),
        ),
    )
    agent_action = "/skills/" + agent["id"] + "/action"
    call("lead", agent_action, dict(action="publish", revision=1))
    call(
        "lead",
        "/skills/" + sid + "/draft",
        dict(draft("团队新版增加兼容性核对。"), revision=3),
    )
    call("lead", action, dict(action="publish", revision=4))
    env = call(
        "lead", "/contexts", dict(name="支付服务", libraries=[lid], search=True)
    )["id"]
    other = call(
        "lead", "/contexts", dict(name="独立验证", libraries=[], activate=False)
    )["id"]
    call(
        "lead", agent_action, dict(action="enable", revision=2, version=1, project=env)
    )
    client.headers.update(auth["lead"])
    screenshots = ROOT / "output" / "playwright"
    screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1366, "height": 860})
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        legacy = False

        def route(r):
            u = urlsplit(r.request.url)
            assert u.hostname == "testserver"
            if legacy and u.query.startswith("inspect_resource="):
                u = u._replace(query="")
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
        check_environment(page, call, screenshots, env, other, lid, rid, agent)
        page.goto("http://testserver/#market")
        title = page.locator(".rm-title").filter(has_text="接口评审指南")
        title.wait_for()
        page.get_by_text("市场 v1 · 未启用").wait_for()
        page.locator(".desk-saved").wait_for(state="hidden", timeout=6000)
        page.screenshot(path=screenshots / "desktop-market.png")
        page.get_by_label("资源类型").select_option("prompt")
        page.locator(".rm-search input").fill("接口")
        title.click()
        page.get_by_text("固定到此环境 · v2").click()
        assert page.get_by_label("查看工作环境").input_value() == env
        page.locator(".rp-confirm").filter(has_text="接口评审助手").wait_for()
        page.screenshot(path=screenshots / "desktop-resource.png")
        page.locator(".rp-history summary").click()
        assert page.locator(".rp-history code").count() == 2
        page.get_by_role("button", name="取消", exact=True).click()
        page.get_by_role("button", name="固定到此环境 · v2").click()
        page.locator(".rp-confirm").wait_for()
        # Changing only the assistant default must invalidate the market preview.
        call(
            "lead",
            "/assistants/default",
            dict(project=env, agent=agent["id"], version=1),
        )
        page.get_by_role("button", name="确认固定").click()
        page.get_by_role("button", name="重新核对配置").click()
        page.get_by_role("button", name="固定到此环境 · v2").click()
        page.locator(".rp-confirm").wait_for()
        # A concurrent override must survive a stale confirmation.
        endpoint = f"/environments/{env}/resources"
        item = next(
            r for r in call("lead", endpoint)["resources"] if r["resource_id"] == rid
        )
        call(
            "lead",
            endpoint,
            dict(resource_id=rid, mode="off", revision=item["revision"], expected=None),
        )
        page.get_by_role("button", name="确认固定").click()
        page.get_by_role("button", name="重新核对配置").click()
        page.locator(".rp-environment strong").filter(
            has_text="本环境已关闭"
        ).wait_for()
        page.get_by_role("button", name="固定到此环境 · v2").click()
        page.get_by_role("button", name="确认固定").click()
        page.get_by_text("环境配置已保存并重新核对。").wait_for()
        page.get_by_label("查看工作环境").select_option(other)
        page.locator(".rp-environment strong").filter(has_text="未启用").wait_for()
        page.keyboard.press("Escape")
        page.get_by_text("市场 v1 · 固定 v2").wait_for()
        assert page.get_by_label("资源类型").input_value() == "prompt"
        page.get_by_role("link", name="资源目录", exact=True).click()
        page.get_by_label("搜索资源目录").fill("接口")
        page.get_by_label("资源来源").select_option("team")
        page.locator(".rd-entry h3 a").filter(has_text="接口评审指南").click()
        page.locator(".rp-environment strong").filter(has_text="本环境固定").wait_for()
        page.go_back()
        page.locator(".rd-entry").first.wait_for()
        assert page.get_by_label("资源来源").input_value() == "team"
        assert page.get_by_label("搜索资源目录").input_value() == "接口"
        page.get_by_role("link", name="资源市场", exact=True).first.click()
        title.wait_for()
        assert page.locator(".rm-search input").input_value() == "接口"
        page.get_by_label("资源类型").select_option("")
        page.locator(".rm-search input").fill("")
        page.locator(".rm-title").filter(has_text="支付接入手册").click()
        page.get_by_text("已纳入环境检索", exact=True).wait_for()
        page.get_by_label("查看工作环境").select_option(other)
        page.get_by_text("未纳入环境检索", exact=True).wait_for()
        page.get_by_role("button", name="使用知识库").click()
        assert page.locator("dialog[open] select").first.input_value() == other
        page.goto("http://testserver/#resources/" + agent["resource_id"])
        page.get_by_text("依赖版本与环境配置冲突", exact=True).wait_for()
        assert not page.locator(".rp-environment .solid").count()
        page.get_by_label("查看工作环境").select_option(other)
        page.locator(".rp-deps").filter(has_text="未纳入检索").wait_for()
        page.get_by_text("固定到此环境 · v1").wait_for()
        client.headers.update(auth["dev"])
        page.goto("http://testserver/#market")
        page.reload()
        page.locator(".rm-title").filter(has_text="支付接入手册").click()
        page.locator(".rp-note").wait_for()
        assert not page.locator(".rp-environment").count()
        assert "内部机密库" not in page.locator(".rp").inner_text()
        page.keyboard.press("Escape")
        title.click()
        page.get_by_text("固定到此环境 · v1").wait_for()
        assert "团队新版" not in page.locator(".rp").inner_text()
        page.keyboard.press("Escape")
        legacy = True
        title.click()
        page.get_by_text("服务暂不支持影响预览", exact=False).wait_for()
        assert not page.locator(".rp-environment .solid").count()
        assert not errors, errors
        browser.close()
        print(
            "PASS desktop profile, access, market and space versions, environment pins and navigation"
        )


if __name__ == "__main__":
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        check(Path(tmp))
