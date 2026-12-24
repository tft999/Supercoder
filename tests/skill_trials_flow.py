"""Paired held-out task comparison and isolation of advisory evidence."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from skill_version_quality import releases, setup


def check(folder):
    _, _, call, team = setup(folder)
    import db
    import skill_trials

    sid = releases(call, team)
    root = "/skills/" + sid
    path = root + "/versions/2/trials"
    info = call("lead", root.replace("/skills/", "/skills?sid="))
    resource = info["resource_id"]
    assert "reason" in call("lead", path)
    module = folder / "check.py"
    module.write_text(
        """
def check(body, case):
    if case=="timeout":
        import time
        time.sleep(3)
    if case=="broken":
        raise RuntimeError("private")
    v2="再刷新" in body
    if case=="old":
        return bool(body) and not v2
    if case=="new":
        return v2
    return bool(body)
""",
        encoding="utf8",
    )
    config = folder / "suites.json"
    os.environ["SUPERCODER_SKILL_SUITES"] = str(config)

    def suite(fixed, holdout, timeout=20):
        spec = dict(
            evaluator=str(module) + ":check",
            version="2026-01",
            fixed=fixed,
            holdout=holdout,
            environment="offline",
            model="none",
            timeout=timeout,
        )
        config.write_text(json.dumps({resource: spec}), encoding="utf8")

    def confirm(url):
        return dict(fingerprint=call("lead", url)["fingerprint"])

    def latest(url):
        return call("lead", url, confirm(url))["history"][0]

    suite(["new"], [" NEW "])
    call("lead", path, status=422)
    suite(["new"], ["old", "stable"])
    call("other", path, status=403)
    call("reader", path, confirm(path), 403)
    call("dev", path, confirm(path), 403)
    call("lead", path, dict(confirm(path), evaluator="override"), 422)
    record = latest(path)
    assert record["applicable"] and record["plan"]["calls"] == 9
    assert record["result"]["lost"] == [2] and record["result"]["gained"] == [1]
    assert record["result"]["outcome"] == "regressed"
    governance = root + "/governance?version=2&revision=4"
    assert call("lead", governance)["advice"] == "reject"
    assert record["result"]["scores"] == dict(none=0, baseline=2, candidate=2)
    db.init_db()
    reader = call("reader", path)
    assert (
        reader["history"][0] == record
        and "stable" not in str(reader)
        and str(module) not in str(reader)
    )
    stale = confirm(path)
    suite(["stable"], ["new"])
    call("lead", path, stale, 409)
    assert not call("reader", path)["history"][0]["applicable"]
    assert call("lead", governance)["advice"] == "defer"
    assert "测试集" in call("lead", governance)["recheck"][0]
    assert latest(path)["result"]["outcome"] == "improved"
    suite(["stable"], [])
    assert latest(path)["result"]["outcome"] == "unchanged"
    first = latest(root + "/versions/1/trials")
    assert first["result"]["scores"] == dict(none=0, candidate=1)
    suite(["broken"], [])
    result = latest(path)["result"]
    assert (
        result["status"] == "incomplete"
        and "scores" not in result
        and "private" not in str(result)
    )
    suite(["timeout"], [], 1)
    assert latest(path)["result"]["status"] == "timeout"
    assert skill_trials.summarize(record["plan"], [])["status"] == "invalid"
    assert (
        skill_trials.summarize(
            record["plan"], [dict(none=False, baseline=True, candidate=1)] * 3
        )["status"]
        == "invalid"
    )
    suite(["new"], ["old"])
    call(
        "lead",
        root + "/draft",
        dict(content=info["content"] + " DRAFT", revision=4, submit=True),
    )
    draft = path + "?draft=true"
    call("reader", draft, status=403)
    plan = confirm(draft)
    result = latest(draft)
    assert result["plan"]["draft_revision"] == 5
    assert "DRAFT" not in str(result)
    assert result["id"] not in str(call("reader", path))
    call("lead", root + "/action", dict(action="publish", revision=5))
    call("lead", draft, plan, 403)
    assert not call("lead", root + "/versions/3/trials")["history"]
    with db._cursor() as c:
        assert c.execute(
            "SELECT current,revision FROM desk_skills WHERE id=?", (sid,)
        ).fetchone()[:] == (3, 6)

    def revoke(*args):
        with db._cursor() as c:
            c.execute("INSERT INTO market_blocks VALUES('skill',?,'test')", (sid,))
        return dict(status="timeout")

    with patch.object(skill_trials, "execute", revoke):
        call("lead", path, confirm(path), 403)
    call("reader", path, status=403)


if __name__ == "__main__":
    with (
        TemporaryDirectory() as tmp,
        patch.dict(os.environ, SUPERCODER_SKILL_SUITES=""),
    ):
        check(Path(tmp))
    print(
        "PASS task trials, regression, holdout, stale evidence, timeouts, unpublished draft and revocation"
    )
