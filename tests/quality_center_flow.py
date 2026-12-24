"""Space quality overview, version-specific tasks and recommendation paths."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from skill_version_quality import setup, releases


def check(folder):
    _, _, call, space = setup(folder)
    import db

    sid = releases(call, space)
    team = space.split("/")[-1]
    center = space + "/quality-center"
    tasks = center + "/tasks"
    info = call("lead", center)

    def work(user):
        return next(s for s in call(user)["spaces"] if s["id"] == team)["quality_work"]

    assert [s["id"] for s in info["skills"]] == [sid]
    assert info["skills"][0]["live"]["advice"] == "defer"
    assert sorted(info["members"]) == ["dev", "lead"]
    assert not call("dev", center)["skills"]
    call("other", center, status=403)
    call("reader", center, status=403)
    call("dev", center + "/" + sid, status=404)
    other = call("lead", "/spaces", dict(name="另一个空间"))["id"]
    otherpath = "/spaces/" + other + "/quality-center"
    assert not call("lead", otherpath)["skills"]
    call("lead", otherpath + "/" + sid, status=404)

    agent = call(
        "lead",
        "/skills/create/" + team,
        dict(
            kind="agent",
            submit=True,
            content=json.dumps(
                dict(
                    name="核对助手",
                    description="检查",
                    role="审核",
                    instructions="检查变更",
                    tags=[],
                    phases=[],
                    references=[sid],
                )
            ),
        ),
    )["id"]
    call("lead", "/skills/" + agent + "/action", dict(action="publish", revision=1))
    pid = call(
        "lead",
        space + "/projects",
        dict(
            name="交付",
            manager="lead",
            phase="开发",
            status="进行中",
            stack="Go",
            goal="验证",
        ),
    )["project_id"]
    call(
        "lead",
        "/assistants/space/" + team,
        dict(
            action="recommend", resource=agent, version=1, project_id=pid, phase="开发"
        ),
    )
    detail = call("lead", center + "/" + sid)
    assert [r["version"] for r in detail["trend"]] == [1, 2]
    assert detail["trend"][0]["errors"] == 1 and detail["trend"][1]["score"] is None
    assert detail["paths"] == [
        dict(pinned=2, agent="核对助手", version=1, project="交付", phase="开发")
    ]

    body = dict(skill=sid, version=2, assignee="dev", note="请核对失败用例")
    call("dev", tasks, body, 403)
    call("lead", otherpath + "/tasks", body, 409)
    call("lead", tasks, dict(body, version=1), 409)
    call("lead", tasks, dict(body, assignee="reader"), 409)
    key = call("lead", tasks, body)["id"]
    call("lead", tasks, body, 409)
    step = tasks + "/" + key
    assert work("dev") == [
        dict(team=team, id=key, name="cache-sync", version=2, action="submit")
    ]
    assert not work("reader") and not work("lead")
    assert call("dev", center)["tasks"][0]["version"] == 2
    call("dev", "/skills/" + sid + "/governance?revision=4&version=2", status=403)
    call("lead", otherpath + "/tasks/" + key, dict(action="cancel", revision=1), 404)
    call("lead", step, dict(action="complete", revision=1), 409)
    call("dev", step, dict(action="submit", revision=1), 422)
    call("dev", step, dict(action="submit", revision=1, response="已补测"))
    assert work("lead")[0]["action"] == "review" and not work("dev")
    assert "已补测" not in str(work("lead"))
    call("dev", step, dict(action="complete", revision=2), 403)
    call("lead", step, dict(action="return", revision=2))
    call("dev", step, dict(action="submit", revision=2, response="过期"), 409)
    call("lead", space + "/member", dict(username="dev", role="viewer"))
    call("dev", center, status=403)
    t = call("lead", center)["tasks"][0]
    assert not t["assignee"] and t["revision"] == 4
    assert work("lead")[0]["action"] == "reassign" and not work("dev")
    call("lead", step, dict(action="reassign", revision=4, assignee="lead"))
    call(
        "lead",
        "/skills/" + sid + "/action",
        dict(action="restore", version=1, revision=4),
    )
    db.init_db()
    t = call("lead", center)["tasks"][0]
    assert t["current"] == 3 and t["version"] == 2
    call("lead", step, dict(action="submit", revision=5, response="复核通过"))
    call("lead", step, dict(action="complete", revision=6))
    assert call("lead", center)["tasks"][0]["state"] == "done"
    assert not work("lead")
    assert call("lead", center)["skills"][0]["live"]["advice"] == "defer"
    new = call("lead", tasks, dict(body, version=3, assignee="lead"))["id"]
    call("lead", tasks + "/" + new, dict(action="cancel", revision=1))
    call("lead", space + "/member", dict(username="dev", role="member"))
    call(
        "lead",
        "/skills/" + sid + "/action",
        dict(action="assign", revision=5, maintainer="dev"),
    )
    assert call("dev", center)["skills"][0]["id"] == sid
    assert not call("dev", center + "/" + sid)["paths"]
    with db._cursor() as c:
        c.execute("INSERT INTO market_blocks VALUES('skill',?,'test')", (sid,))
    assert not call("lead", center)["skills"] and not call("lead", center)["tasks"]
    call("lead", center + "/" + sid, status=404)


if __name__ == "__main__":
    with (
        TemporaryDirectory() as tmp,
        patch.dict(os.environ, SUPERCODER_SKILL_SUITES=""),
    ):
        check(Path(tmp))
    print("PASS quality overview, dependency paths, task lifecycle and permissions")
