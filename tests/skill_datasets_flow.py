"""Shared datasets, frozen revisions and manual results in a disposable space."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from skill_version_quality import setup, releases


def check(folder):
    _, _, call, root = setup(folder)
    import db

    sid = releases(call, root)
    url = root + "/datasets"
    create = "/skills/create/" + root.split("/")[-1]
    word = call(
        "lead",
        create,
        dict(
            content="---\nname: offer-docx\ndescription: 文档处理\n---\n"
            + chr(96) * 3
            + 'json\n{"operations":["join_runs"]}\n'
            + chr(96) * 3,
            submit=True,
        ),
    )["id"]
    call("lead", "/skills/" + word + "/action", dict(action="publish", revision=1))
    system = call("dev", url + "/system_" + word)
    assert len(system["cases"]) == 10 and system["cases"][1]["expected"] == "Lin / Lin"
    call("reader", url, status=403)
    call("other", url, status=403)
    case = dict(name="固定", input="input 1", expected=" ok ")
    holdout = dict(
        name="私有样本",
        input="private",
        expected="yes",
        rule="contains",
        split="holdout",
    )
    body = dict(name="处理规范", cases=[case, holdout], skills=[sid, word])
    call("dev", url, body, 403)
    call("lead", url, dict(body, cases=[case, dict(holdout, input=" INPUT 1 ")]), 422)
    call("lead", url, dict(body, cases=[holdout]), 422)
    call("lead", url, dict(body, evaluator="override"), 422)
    call("lead", url, dict(body, id=system["id"]), 404)
    other = (
        "/spaces/" + call("lead", "/spaces", dict(name="独立空间"))["id"] + "/datasets"
    )
    call("lead", other, body, 422)
    result = call("lead", url, body)
    detail = url + "/" + result["id"]
    call("lead", other + "/" + result["id"], status=404)
    call("lead", url, body, 409)
    call("lead", other, dict(body, **result), 404)
    assert "private" not in str(call("dev", url))
    member = call("dev", detail)
    assert (
        member["holdout"] == 1
        and len(member["cases"]) == 1
        and "private" not in str(member)
    )
    original = call("lead", detail)
    assert original["cases"][0]["expected"] == " ok "
    target = next(t for t in original["targets"] if t["skill"] == sid)
    run = detail + "/observations"
    capture = dict(target, revision=1, outputs=["ok", "yes!"])
    call("dev", run, capture, 403)
    call("lead", run, dict(capture, outputs=["ok"]), 422)
    call("lead", run, dict(capture, digest="stale"), 409)
    assert call("lead", run, capture)["passed"] == [False, True]
    assert not call("dev", detail)["runs"]
    assert not call("lead", "/skills/" + sid + "/versions/2/trials")["history"]
    import llm

    batches = detail + "/batches"
    query = batches + "?revision=1&skill=" + sid

    def reply(messages, **kwargs):
        if messages[-1]["content"] == "private":
            raise llm.LLMError("private-error")
        return " ok " if "再刷新" in messages[0]["content"] else "wrong"

    fake = llm.FakeLLM(reply)
    with patch.object(llm, "get_llm", return_value=fake):
        call("dev", query, status=403)
        config = call("lead", query)
        plan = dict(
            skill=sid, revision=1, targets=config["versions"], engine=config["engine"]
        )
        call("dev", batches, plan, 403)
        call(
            "lead",
            batches,
            dict(plan, targets=[dict(plan["targets"][0], digest="bad")]),
            409,
        )
        call("lead", batches, dict(plan, targets=plan["targets"][:1] * 2), 422)
        batch = call("lead", batches, plan)
        history = call("lead", query)
        assert (
            history["active"]["id"] == batch["id"]
            and history["active"]["status"] == "complete"
        )
        assert len(fake.calls) == 4 and " ok " not in str(fake.calls)
        assert [r.get("passed") for r in history["results"]] == [
            True,
            False,
            None,
            None,
        ]
        assert "private-error" not in str(history)
        assert not call("lead", "/skills/" + sid + "/versions/2/trials")["history"]
    with patch.object(llm, "get_llm", return_value=None):
        call("lead", batches, plan, 409)
    revised = dict(body, **result, description="修订", cases=[case])
    assert call("lead", url, revised)["revision"] == 2
    call("lead", url, revised, 409)
    call("lead", run, capture, 409)
    call("lead", batches, plan, 409)
    db.init_db()
    assert call("lead", query)["results"] == history["results"]
    assert not call("lead", detail)["runs"]
    assert call("lead", detail + "?revision=1")["runs"][0]["passed"] == [False, True]
    assert "private" not in str(call("dev", detail + "?revision=1"))
    registry = folder / "test.json"
    rid = call("lead", "/skills?sid=" + sid)["resource_id"]
    registry.write_text(
        json.dumps(
            {
                rid: dict(
                    version="suite-1",
                    model="none",
                    environment="offline",
                    fixed=["private-fixed"],
                    holdout=["secret-case"],
                    evaluator="private_module:run",
                )
            }
        )
    )
    os.environ["SUPERCODER_SKILL_SUITES"] = str(registry)
    ext = call("dev", url + "/system_" + sid)
    assert (
        not ext["cases"]
        and ext["holdout"] == 1
        and "private" not in str(ext)
        and "secret-case" not in str(ext)
    )
    with db._cursor() as c:
        c.execute("INSERT INTO market_blocks VALUES('skill',?,'test')", (sid,))
    assert sid not in call("lead", detail)["skills"]
    call("dev", url + "/system_" + sid, status=404)


if __name__ == "__main__":
    with (
        TemporaryDirectory() as tmp,
        patch.dict(os.environ, SUPERCODER_SKILL_SUITES=""),
    ):
        check(Path(tmp))
    print(
        "PASS team dataset revisions, permissions, private cases, actual outputs and system suites"
    )
