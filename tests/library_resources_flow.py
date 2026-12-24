"""Exercise real Office extraction, privacy, retrieval settings and outputs in an isolated DB."""

import sys, io, base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run, db


def check(root):
    client = TestClient(run.team(root))
    import library_resources as res
    import llm

    for u in ("a", "b"):
        run.add_user(u, password="test-password")
    tokens = {u: db.issue_api_token(u)["token"] for u in ("a", "b")}

    def call(path, body=None, user="a", status=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            json=body,
            headers={"Authorization": "Bearer " + tokens[user]},
        )
        assert r.status_code == status, (path, r.status_code, r.text[:200])
        return (
            r.json()
            if r.headers["content-type"].startswith("application/json")
            else r.content
        )

    ctx = call("")["contexts"][0]["id"]
    t = call("/spaces", {"name": "产品"})["id"]
    req = call(f"/spaces/{t}/invite", {"username": "b"})
    call("/requests/" + req["id"], {"accept": True}, "b")

    def create(name, **options):
        return (
            "/" + call(f"/spaces/{t}/libraries", dict(name=name, options=options))["id"]
        )

    lib = create(
        "资料",
        keep=True,
        size=200,
        overlap=40,
        limit=1,
        strategy="hybrid",
        focus=["财务"],
        density="detailed",
    )
    faq = create("解答", category="faq")
    assert not call(faq + "/items")["options"]["wiki"]
    call(
        faq + "/documents",
        dict(
            title="退费时间",
            body="三个工作日",
            faq=True,
            aliases=["几天到账"],
            exclude=["退费时间修改"],
        ),
    )
    assert call("/search?q=几天到账")[0]["score"] == 1
    assert not call("/search?q=退费时间修改")
    # An accessible personal result must never appear in a space, even when
    # the caller supplies its library or item ID directly.
    private = next(b["id"] for b in call("")["books"] if b["kind"] == "personal")
    note = call(f"/{private}/documents", dict(title="几天到账", body="个人判断"))["id"]
    assert call("/overview?opened=" + note)["opened"][0]["id"] == note
    assert call("/overview?opened=" + note, user="b")["opened"] == []
    target = call("/spaces", {"name": "引用测试"})["id"]
    call("/overview?space_id=" + target, user="b", status=403)
    call("/search?space_id=" + target + "&q=几天到账", user="b", status=403)
    assert call("/overview?space_id=" + target)["recent"] == []
    assert not call(f"/search?space_id={t}&lid={private}&q=几天到账")
    call(faq + "/share", dict(team="引用测试", enabled=True))
    page = call("/overview?space_id=" + target)
    assert {i["library"] for i in page["recent"]} == {faq[1:]}
    assert set(page["stats"]) == {faq[1:]}
    assert [
        i["library"] for i in call("/search?space_id=" + target + "&q=几天到账")
    ] == [faq[1:]]
    call(faq + "/share", dict(team="引用测试", enabled=False))
    assert not call("/search?space_id=" + target + "&q=几天到账")
    call(faq + "/documents", dict(title="错误", body="正文"), status=422)
    call(faq + "/pages", dict(title="主题", refs=["x"], body="内容"), status=409)
    x = Workbook()
    x.active.append(["业务", "付款要求"])
    p = Presentation()
    slide = p.slides.add_slide(p.slide_layouts[0])
    slide.shapes.title.text = "付款要求"
    ids = []
    for obj, fmt in [(x, "xlsx"), (p, "pptx")]:
        data = io.BytesIO()
        obj.save(data)
        key = call(
            lib + "/documents",
            dict(
                title="样例." + fmt,
                file=base64.b64encode(data.getvalue()).decode(),
                format=fmt,
                folder="规范",
                tags=["制度"],
            ),
        )["id"]
        assert call(lib + "/original/" + key) == data.getvalue()
        assert "付款要求" in call(lib + "/read/" + key)["body"]
        ids.append(key)
    assert len(call("/search?q=付款要求")) == 1
    assert call("/search?q=制度")[0]["tags"] == ["制度"]
    call(
        lib + "/documents",
        dict(title="拒绝", url="https://127.0.0.1/private"),
        status=422,
    )
    with patch.object(
        res, "public_html", return_value=b"<p>Article</p><script>bad()</script>"
    ):
        html = call(lib + "/documents", dict(title="网页", url="https://example.org/"))[
            "id"
        ]
        assert call(lib + "/read/" + html)["body"] == "Article"
    topic = dict(title="支付", refs=ids)
    fake = llm.FakeLLM("付款材料 [1]")
    with patch.object(llm, "get_llm", return_value=fake):
        text = call(lib + "/preview", topic)
        assert "财务" in fake.calls[0][0]["content"]
        call(lib + "/pages", dict(**topic, **text))
    assert len(call(lib + "/graph")["links"]) == 2
    rev = lib + "/revise/" + ids[0]
    call(rev, dict(body="修订文本", version=1), "b", 403)
    call(
        lib + "/settings",
        dict(name="资料", options=dict(members_edit=True, members_wiki=True)),
    )
    call(rev, dict(body="修订文本", version=1), "b")
    call(rev, dict(body="冲突文本", version=1), "b", 409)
    assert "付款要求" in call(lib + "/read/" + ids[0])["history"][0]["body"]
    call(lib + "/pages", dict(**topic, version=1, body="成员维护"), "b")
    call(
        lib + "/settings",
        dict(
            name="资料",
            options=dict(
                mode="manual", members_upload=False, agent=False, allow_share=False
            ),
        ),
    )
    call(lib + "/preview", topic, status=409)
    call(lib + "/pages", dict(**topic, version=2, body="禁止操作"), "b", 403)
    call(lib + "/documents", dict(title="修改", body="文档"), "b", 403)
    call(lib + "/share", dict(team="不存在", enabled=True), status=404)
    call("/contexts", dict(id=ctx, name="检索", libraries=[lib[1:], faq[1:]]))
    assert len(call("/context")["books"]) == 1
    call(lib + "/read/" + html + "?active=true", status=403)
    artifact = dict(name="成果.md", body="独有交付物", task="复盘", agent=True)
    call("/outputs", artifact, status=403)
    call("/toolbox/" + ctx, dict(search=False, artifacts=True))
    assert not call("/context")["books"]
    key = call("/outputs", artifact)["id"]
    assert call("/outputs", artifact)["version"] == 2
    assert [i["version"] for i in call("/overview?project_id=" + ctx)["outputs"]] == [2]
    assert not call("/overview?project_id=" + ctx, user="b")["outputs"]
    assert not call("/outputs", user="b")
    call("/outputs/" + key + "/file", user="b", status=404)
    assert not call("/search?q=独有交付物")
    target = call(lib + "/documents", dict(title="成果", artifact=key))["id"]
    call("/outputs/" + key + "/remove", {})
    assert call(lib + "/read/" + target)["body"] == "独有交付物"
    print(
        "PASS Office files, HTML, FAQ, metadata, graph, policy, contextual tools and private outputs"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
