"""Offline contract, evidence and release boundaries."""

from pathlib import Path
from tempfile import TemporaryDirectory

from skill_version_quality import setup, releases


def check(folder):
    _, _, call, root = setup(folder)
    import db
    import skill_assessment

    sid = releases(call, root)
    path = "/skills/" + sid
    first = path + "/versions/1/assessment"
    second = path + "/versions/2/assessment"
    info = call("lead", first)
    assert info["open_errors"] == 1 and info["health"] == "unconfigured"
    assert "open_errors" not in call("reader", first)
    assert "私有反馈内容" not in str(info)
    call("other", first, status=403)
    call("lead", path + "/versions/999/assessment", status=404)

    target = dict(digest=info["digest"], revision=0)
    rule = dict(path="SKILL.md", op="contains", text="时间戳")
    contract = dict(target, rules=[rule, dict(rule, op="excludes", text="刷新")])
    call("reader", first + "/contract", contract, 403)
    call("dev", first + "/contract", contract, 403)
    call("lead", first + "/run", target, 409)
    for rules in (
        [],
        [rule, rule],
        [dict(rule, text=" ")],
        [dict(rule, path="../test")],
    ):
        call("lead", first + "/contract", dict(target, rules=rules), 422)
    call("lead", second + "/contract", contract, 409)
    frozen = call("lead", first + "/contract", contract)
    assert frozen["health"] == "pending"
    call("lead", first + "/contract", contract, 409)
    call("lead", first + "/run", target, 409)
    target["revision"] = 1
    call("lead", first + "/run", dict(target, passed=True), 422)
    call("reader", first + "/run", target, 403)
    tested = call("lead", first + "/run", target)
    assert tested["health"] == "failed"
    run = tested["history"][0]["runs"][0]
    assert run["evidence"] == [dict(passed=True, line=5), dict(passed=False, line=3)]
    assert call("reader", second)["health"] == "unconfigured"

    action = path + "/action"
    call("lead", action, dict(action="assign", revision=4, maintainer="dev"))
    call("dev", first + "/contract", dict(target, rules=[rule]))
    assert call("lead", first)["health"] == "pending"
    call("dev", first + "/run", target, 409)
    target["revision"] = 2
    assert call("dev", first + "/run", target)["health"] == "passed"
    db.init_db()
    saved = call("reader", first)
    assert saved["history"][1]["runs"][0] == run
    assert saved["history"][0]["runs"][0]["actor"] == "dev"
    with db._cursor() as c:
        c.execute(
            "DELETE FROM kb_members WHERE team=? AND username='reader'",
            (root.split("/")[-1],),
        )
        c.execute("INSERT INTO market_blocks VALUES('skill',?,'test')", (sid,))
    call("lead", first, status=403)
    call("dev", first + "/run", target, 403)
    with db._cursor() as c:
        c.execute("DELETE FROM market_blocks WHERE kind='skill' AND resource=?", (sid,))
    call("reader", first, status=403)
    original = skill_assessment.VERIFIER
    try:
        skill_assessment.VERIFIER = "next"
        assert call("lead", first)["health"] == "outdated"
    finally:
        skill_assessment.VERIFIER = original
    call("lead", action, dict(action="assign", revision=5, maintainer="lead"))
    call("dev", first + "/run", target, 403)
    call("lead", action, dict(action="restore", revision=6, version=1))
    restored = call("lead", path + "/versions/3/assessment")
    assert restored["restored_from"] == 1 and restored["digest"] == info["digest"]
    assert restored["release_id"] != info["release_id"] and not restored["history"]
    assert call("lead", first)["health"] == "passed"
    with db._cursor() as c:
        c.execute(
            "UPDATE desk_skill_versions SET files=? WHERE skill=? AND version=1",
            ('{"references/check.md":"verify"}', sid),
        )
    changed = call("lead", first)
    assert changed["health"] == "changed" and changed["digest"] != info["digest"]
    call("lead", first + "/run", target, 409)
    target["digest"] = changed["digest"]
    call("lead", first + "/run", target, 409)
    call(
        "lead",
        first + "/contract",
        dict(target, rules=[dict(rule, path="references/check.md", text="verify")]),
    )
    assert call("lead", first + "/run", dict(target, revision=3))["health"] == "passed"
    call("lead", action, dict(action="retire", revision=7))
    call("lead", first, status=403)
    call("dev", first, status=403)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
    print(
        "PASS frozen rules, version isolation, evidence, stale checks and permissions"
    )
