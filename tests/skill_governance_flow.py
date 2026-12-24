"""Advisory review must remain isolated from existing approval writes."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from skill_version_quality import setup


def check(folder):
    _, _, call, space = setup(folder)
    import assistants
    import db

    create = "/skills/create/" + space.split("/")[-1]
    content = "---\nname: audit-case\ndescription: 复核\n---\n核对来源"
    item = call(
        "lead",
        create,
        dict(content=content, submit=True, template_release="builtin_evidence@1"),
    )
    sid = item["id"]
    root = "/skills/" + sid
    action = root + "/action"
    draft = root + "/governance?draft=true&revision="
    first = call("lead", draft + "1")
    assert first["advice"] == "defer" and first["lifecycle"]["publication"] == "new"
    assert first["template"]["release"] == "builtin_evidence@1"
    call("lead", action, dict(action="publish", revision=1))
    call("lead", draft + "1", status=409)
    live = root + "/governance?version=1&revision="
    for user in ("other", "reader", "dev"):
        call(user, live + "2", status=403)
    call("lead", action, dict(action="restore", version=1, revision=1), 409)

    plugin = folder / "trial.py"
    plugin.write_text("def check(body,case): return bool(body)", encoding="utf8")
    config = folder / "suites.json"
    config.write_text(
        json.dumps(
            {
                item["resource_id"]: dict(
                    evaluator=str(plugin) + ":check",
                    version="1",
                    environment="local",
                    model="none",
                    fixed=["one"],
                    holdout=["two"],
                )
            }
        )
    )
    os.environ["SUPERCODER_SKILL_SUITES"] = str(config)
    trial = root + "/versions/1/trials"

    def execute(path):
        call("lead", path, dict(fingerprint=call("lead", path)["fingerprint"]))

    assessment = root + "/versions/1/assessment"
    target = dict(revision=0, digest=call("lead", assessment)["digest"])
    call(
        "lead",
        assessment + "/contract",
        dict(target, rules=[dict(path="SKILL.md", op="contains", text="来源")]),
    )
    call("lead", assessment + "/run", dict(target, revision=1))
    execute(trial)
    assert call("lead", live + "2")["advice"] == "accept"
    template = next(x for x in assistants.BUILTINS if x["id"] == "evidence")
    with patch.dict(template, instructions="changed"):
        stale = call("lead", live + "2")
        assert stale["advice"] == "defer" and "模板" in stale["recheck"][0]
        assert not call("reader", trial)["history"][0]["applicable"]
        changed = call("lead", space + "/quality-center")["skills"][0]["live"]
        assert changed["recheck"] and changed["score"] is None
    agent = call(
        "lead",
        create,
        dict(
            kind="agent",
            submit=True,
            content=json.dumps(
                dict(
                    name="复核助手",
                    description="核查",
                    role="审核员",
                    instructions="核实原文",
                    tags=[],
                    phases=[],
                    references=[sid],
                )
            ),
        ),
    )["id"]
    call("lead", "/skills/" + agent + "/action", dict(action="publish", revision=1))
    call("lead", "/skills/" + agent + "/governance?version=1&revision=2", status=403)
    call("dev", action, dict(action="enable", revision=2, version=1))
    call(
        "lead",
        root + "/draft",
        dict(content=content.replace("来源", "条目"), revision=2, submit=True),
    )
    call("reader", draft + "3", status=403)
    execute(trial + "?draft=true")
    review = call("lead", draft + "3")
    dashboard = call("lead", space + "/quality-center")
    assert dashboard["skills"][0]["draft"]["failed_rules"] == [1]
    assert dashboard["skills"][0]["live"]["advice"] == "accept"
    assert review["advice"] == "reject" and review["failed_rules"] == [1]
    assert review["outcome"] == "unchanged" and review["impact"]["target_agents"] == 1
    # A human can still publish despite advice. No previous run becomes release evidence.
    call("lead", action, dict(action="publish", revision=3))
    assert not call("lead", root + "/versions/2/trials")["history"]
    call("lead", action, dict(action="list", revision=4))
    preview = call("lead", live + "4")
    assert preview["restore"] and preview["next_version"] == 3
    assert preview["impact"]["pending_market"] and preview["impact"]["people"] == 1
    assert preview["impact"]["agents"][0]["pinned"] == 1
    call("lead", action, dict(action="restore", revision=4, version=1))
    call("lead", live + "4", status=409)
    restored = call("lead", root + "/governance?version=3&revision=5")
    assert restored["restored_from"] == 1 and restored["advice"] == "defer"
    assert not restored["impact"]["pending_market"]
    assert call("dev", "/skills?sid=" + sid)["enabled"] == 1
    call("lead", action, dict(action="retire", revision=5))
    retired = call("lead", live + "6")
    assert retired["lifecycle"]["publication"] == "retired" and retired["restore"]
    with db._cursor() as c:
        c.execute("INSERT INTO market_blocks VALUES('skill',?,'blocked')", (sid,))
    call("lead", live + "6", status=403)


if __name__ == "__main__":
    with (
        TemporaryDirectory() as folder,
        patch.dict(os.environ, SUPERCODER_SKILL_SUITES=""),
    ):
        check(Path(folder))
    print(
        "PASS lifecycle, source changes, advisory review, assistant lineage and restore impact"
    )
