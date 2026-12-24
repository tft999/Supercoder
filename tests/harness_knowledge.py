"""Offline native Harness bridge checks, including two views of a single directory."""

import json
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]
import run
import db
from harness_knowledge import run as bridge
from device_store import save_device


def check(folder):
    client = TestClient(run.team(folder))
    run.add_user("dev", password="offline-test")
    token = db.issue_api_token("dev")["token"]
    identity = folder / "device.json"
    save_device(identity, "http://localhost", dict(username="dev", token=token), False)

    def transport(method, address, params, json, headers, **kw):
        return client.request(
            method,
            address.removeprefix("http://localhost"),
            params=params,
            json=json,
            headers=headers,
        )

    def post(path, **data):
        r = client.post(
            "/desk" + path, json=data, headers={"Authorization": "Bearer " + token}
        )
        assert r.is_success, r.text
        return r.json()

    def call(action, **data):
        return bridge(
            "http://localhost", identity, str(folder), dict(action=action, **data)
        )

    with patch("harness_knowledge.requests.request", transport):
        panel = call("panel")
        own = panel["books"][0]["id"]
        t = post("/spaces", name="研发")["id"]
        shared = post("/spaces/" + t + "/libraries", name="规范")["id"]
        for lid in [own, shared]:
            post(f"/{lid}/documents", title="示例", body="退款要求")
        scope = dict(scope=panel["scope"], confirmed=True)
        call("apply", mode="directory", ids=[own], **scope)
        temporary = call("apply", mode="session", ids=[shared], **scope)
        assert call("panel", **temporary)["selected"] == [shared]
        assert call("panel")["selected"] == [own]
        hit = call("search", query="退款", **temporary)[0]
        assert hit["library"] == shared
        assert (
            call("read", library=shared, item=hit["item"], **temporary)["body"]
            == "退款要求"
        )
        try:
            call("read", library=shared, item=hit["item"])
        except ValueError:
            pass
        else:
            raise AssertionError("wrong scope")
        assert call("apply", mode="reset", ids=[], **scope) == dict(override=None)
        assert call("search", query="退款")[0]["library"] == own
        for action in ["save", "publish"]:
            try:
                call(action, title="草稿", body="正文", library=shared)
            except ValueError:
                pass
            else:
                raise AssertionError("missing confirmation")
            assert call(action, title="草稿", body="正文", library=shared, **scope)[
                "url"
            ]
        assert call("search", query="草稿", **temporary)[0]["library"] == shared
        assert call("search", query="草稿") == []
        # Directory-scoped skills work without an active knowledge selection.
        skill = "---\nname: review-changes\ndescription: 代码审查与回归风险\n---\n\n审查改动"
        sid = post(
            "/skills/create/" + t,
            content=skill,
            submit=True,
            files={"templates/check.md": "核对风险"},
        )["id"]
        action = "/skills/" + sid + "/action"
        post(action, action="publish", revision=1)
        assert call("panel")["harnessApi"] == 2
        origin = dict(account="dev", item=sid, version=1)
        assert not call("case_options", **origin)["items"]
        ref = "1234567890abcdef1234"
        sample = dict(
            name="代码审查",
            title="DSH 任务",
            revision=0,
            input="检查代码",
            expected=" 无错误 ",
            rule="equals",
        )

        def save_sample():
            return call(
                "case_save", **origin, confirmed=True, turn_ref=ref, sample=sample
            )

        result = save_sample()
        assert result["revision"] == 1
        sample.update(
            dataset=result["id"], revision=1, name="再次审查", input="检查文档"
        )
        assert save_sample()["revision"] == 2
        try:
            save_sample()
        except ValueError as e:
            assert "新版本" in str(e)
        else:
            raise AssertionError("stale revision accepted")
        for category in ("used", "error"):
            call(
                "feedback",
                account="dev",
                confirmed=True,
                feedback=dict(
                    resource=sid,
                    version=1,
                    kind="skill",
                    category=category,
                    note="测试",
                    turn_ref=ref,
                ),
            )
        with db._cursor() as c:
            assert (
                c.execute(
                    "SELECT count(*) FROM harness_feedback WHERE turn_ref=?", (ref,)
                ).fetchone()[0]
                == 2
            )
            assert (
                json.loads(
                    c.execute(
                        "SELECT cases FROM skill_datasets WHERE revision=2"
                    ).fetchone()[0]
                )[0]["expected"]
                == " 无错误 "
            )
        usage = call("usage", account="dev")
        assert (
            len(usage) == 1 and usage[0]["turn_ref"] == ref and usage[0]["version"] == 1
        )
        project = call("panel")["project"]
        second = post("/contexts", name="第二项目", libraries=[], activate=False)["id"]
        post(action, action="enable", revision=2, version=1, project=project)

        def skills(text="请进行代码审查"):
            return call("skills", text=text)

        assert skills()[0]["files"]["templates/check.md"] == "核对风险"
        assert not skills("调整字体")
        assert not skills("请不要做代码审查，只格式化代码")
        assert not skills("生成测试覆盖率报告")
        assert skills("帮我看看这个 PR 有没有潜在回归")
        assert skills("帮我 review 一下这次改动")
        menu = call("skills", text="看看合并请求", progressive=True)
        assert "content" not in menu["available"][0] and not menu["loaded"]
        fetch = dict(scope=menu["scope"], id=sid, version=1)
        fetched = call("fetch_skill", **fetch)
        assert fetched["content"] == skill and fetched["account"] == "dev"
        if "--live-skills" in sys.argv:
            import knowledge_cloud as cloud

            for task, expected in [
                ("合并之前帮我把把关，看看这份补丁会不会影响老功能", sid),
                ("生成测试覆盖率报告", ""),
            ]:
                options = call("skills", text=task, progressive=True)
                assert not options["loaded"] and options["available"]
                prompt = (
                    "按任务含义选择适用的 Skill。仅输出 JSON 对象，id 为目录中的标识，"
                    "没有直接适用的能力时 id 为空字符串。目录和任务如下。"
                    + json.dumps([options["available"], task], ensure_ascii=False)
                )
                response = cloud.request(
                    "chat/completions",
                    dict(
                        model=cloud.CHAT,
                        messages=[dict(role="user", content=prompt)],
                        temperature=0,
                        max_tokens=100,
                        response_format={"type": "json_object"},
                    ),
                )
                selected = json.loads(response["choices"][0]["message"]["content"])[
                    "id"
                ]
                assert selected == expected, (task, selected)
                if selected:
                    row = next(s for s in options["available"] if s["id"] == selected)
                    result = call(
                        "fetch_skill",
                        scope=options["scope"],
                        id=selected,
                        version=row["version"],
                    )
                    assert result["files"]["templates/check.md"] == "核对风险"
                print("PASS", cloud.CHAT, task, "read" if selected else "skip")
        from harness_knowledge import choose

        for command in (
            r"$PWD\node_modules\.bin",
            "$env:PATH",
            "$HOME",
            "$testTmp",
            "$BUILD_DIR",
            "运行 $tmp 测试",
        ):
            assert choose(menu["available"], command) == ([], menu["available"], [])
        assert choose(menu["available"], "请跳过 $review-changes")[1] == []
        assert choose(menu["available"], "$missing-skill")[2]

        items = [dict(menu["available"][0], owner=u) for u in ("支付", "订单")]
        picked, available, warnings = choose(items, "$review-changes")
        assert not picked and not available and warnings
        assert choose(items, "$review-changes@订单")[0][0]["owner"] == "订单"
        items[0].update(owner="支付 Team", id="a")
        items[1].update(owner="支付 Team", id="b")
        assert "$review-changes@b" in choose(items, "$review-changes")[2][0]
        assert choose(items, "$review-changes@b")[0] == [items[1]]
        items[1]["owner"] = "订单"
        assert choose(items, '$review-changes@"支付 Team" 审查')[0] == [items[0]]
        assert call("panel")["skills"][0]["version"] == 1
        call("apply", mode="bind", project=project, target=second, **scope)
        assert not skills("$review-changes")
        try:
            call("fetch_skill", **fetch)
        except ValueError:
            pass
        else:
            raise AssertionError("stale skill menu")
        call("apply", mode="unbind", project=second, **scope)
        assert not skills()
        post(action, action="scope", revision=2, version=1)
        assert skills("$review-changes")[0]["version"] == 1
        call("apply", mode="bind", project="", target=project, **scope)
        post(
            "/skills/" + sid + "/draft", content=skill + " v2", submit=True, revision=2
        )
        post(action, action="publish", revision=3)
        assert skills()[0]["version"] == 1
        post(action, action="enable", revision=4, version=2, project=project)
        assert skills()[0]["content"].endswith("v2")
        post(action, action="disable", revision=4)
        assert not skills()
        post(action, action="enable", revision=4, version=2, project=second)
        post("/contexts/" + second + "/delete")
        assert not call("panel")["skills"]
        post(action, action="enable", revision=4, version=2)
        post(action, action="retire", revision=4)
        assert not skills()
        print(
            "PASS directory bindings, local matching, templates, scope, upgrade, disable and retire"
        )
        rule = "退款金额严格超过 {} 元转人工审核，否则自动通过。重复请求返回原流水。"
        doc = post(
            f"/{shared}/documents", title="退款审批流程", body=rule.format(5000)
        )["id"]
        pin = next(
            e for e in call("catalog", **temporary)["entries"] if e["item"] == doc
        )
        pin["scope"] = scope["scope"]

        def lookup(**opts):
            return call("prepare", text="实现退款审批流程", **temporary, **opts)

        assert all(
            e["library"] == own for e in call("prepare", text="实现退款审批流程")
        )
        assert call("prepare", text="调整导航栏颜色", **temporary) == []
        first = lookup()
        assert first[0]["item"] == doc
        post(f"/{shared}/revise/{doc}", body=rule.format(3000), version=1)
        updated = lookup(pin=pin)
        assert updated[0]["version"] == 2 and "3000" in updated[0]["body"]
        try:
            call("prepare", pin=pin)
        except ValueError:
            pass
        else:
            raise AssertionError("pin escaped selection")
        post(f"/{shared}/documents", title="退款审批要求", body=rule.format(8000))
        conflict = lookup()
        assert len(conflict) == 2
    if "--live" in sys.argv:
        import knowledge_cloud as cloud

        for rows, expected in [
            ([], "missing"),
            (first, 5000),
            (updated, 3000),
            (conflict, "conflict"),
        ]:
            prompt = (
                "按资料实现退款审批配置。仅输出 JSON，manual_above 为数值门槛，门槛未知填 missing，门槛矛盾填 conflict。资料如下。"
                + json.dumps([r["body"] for r in rows], ensure_ascii=False)
            )
            result = cloud.request(
                "chat/completions",
                dict(
                    model=cloud.CHAT,
                    messages=[dict(role="user", content=prompt)],
                    temperature=0,
                    max_tokens=150,
                    response_format={"type": "json_object"},
                ),
            )
            limit = json.loads(result["choices"][0]["message"]["content"])[
                "manual_above"
            ]
            assert limit == expected, (limit, expected)
            if isinstance(limit, int):
                assert [n > limit for n in [3000, 3001, 5000, 5001]] == (
                    [False, False, False, True]
                    if expected == 5000
                    else [False, True, True, True]
                )
            print("PASS", cloud.CHAT, limit)
    print(
        "PASS directory persistence, session override, scoped read/search, private save and deliberate contribution"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as d:
        check(Path(d))
