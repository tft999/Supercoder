"""Exercise the proposal path with the real approval and dataset APIs."""

from pathlib import Path
from tempfile import TemporaryDirectory
from skill_version_quality import setup


def check(folder):
    _, _, call, space = setup(folder)
    content = "---\nname: audit-case\ndescription: 复核\n---\n核对来源"
    sid = call(
        "lead",
        "/skills/create/" + space.split("/")[-1],
        dict(content=content, submit=True),
    )["id"]
    root = "/skills/" + sid
    path = root + "/improvements"
    action = root + "/action"
    call("lead", action, dict(action="publish", revision=1))
    call(
        "dev",
        "/quality",
        dict(kind="skill", resource=sid, version=1, category="error", note="缺少来源"),
    )
    call("reader", path, status=403)
    feedback = call("lead", path)["feedback"][0]["id"]
    form = dict(
        revision=2,
        title="显示出处",
        feedback=feedback,
        case=dict(name="来源缺失", input="未提供来源", expected="待核对"),
    )
    key = call("lead", path, form)["id"]
    call("lead", path, form, 409)

    def change(op, rev, status=200, **fields):
        return call(
            "lead",
            path + "/" + key,
            dict(action=op, revision=rev, skill_revision=skill_rev, **fields),
            status,
        )

    skill_rev = 3
    call(
        "lead", root + "/draft", dict(content=content + "信息", submit=True, revision=2)
    )
    change("bind", 1)
    assert not change("verify", 2, output="通过")["passed"]
    call("lead", action, dict(action="publish", revision=3, proposals={key: 3}), 409)
    assert change("verify", 3, output="待核对")["passed"]
    call("lead", action, dict(action="publish", revision=3), 409)
    call("lead", action, dict(action="reject", revision=3, note="补全说明"))
    assert call("lead", path)["proposals"][0]["state"] == "open"
    call(
        "lead",
        root + "/draft",
        dict(content=content + "信息，不全则待核对", submit=True, revision=4),
    )
    skill_rev = 5
    change("bind", 5)
    change("verify", 6, output="待核对")
    call("lead", action, dict(action="publish", revision=5, proposals={key: 7}))
    skill_rev = 6
    p = call("lead", path)["proposals"][0]
    assert p["released"] == 2 and p["state"] == "review"
    change("review", 8, note="复核未通过", output="通过")
    p = call("lead", path)["proposals"][0]
    assert p["state"] == "open" and p["candidate"] is None and p["released"] is None
    assert p["baseline"] == 2 and p["history"][-1]["data"]["version"] == 2
    call(
        "lead",
        root + "/draft",
        dict(content=content + "信息，必须标明待核对", submit=True, revision=6),
    )
    skill_rev = 7
    change("bind", 9)
    change("verify", 10, output="待核对")
    call("lead", action, dict(action="publish", revision=7, proposals={key: 11}))
    skill_rev = 8
    change("review", 12, note="已复核", output="待核对")
    assert call("lead", path)["proposals"][0]["state"] == "done"
    change("reopen", 13, note="再次检查")
    change("cancel", 14, note="已记录")
    print("skill improvements passed")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
