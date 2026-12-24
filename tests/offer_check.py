import sys
from pathlib import Path
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from offer_check import CASES, evaluate, operations, extend_manifest, proposal_prompt
import hashlib
import skill_revision


def policy(names):
    return "测试\n```json\n" + json.dumps({"operations": names}) + "\n```"


for case, name in CASES.items():
    ops = [name]
    if name == "drop_heading":
        ops.append("drop_disabled")
    assert evaluate("", case)[0] == 1, case
    assert evaluate(policy(ops), case)[0] == 0, case
    assert evaluate(policy(list(CASES.values())), case)[0] == 0, case
    assert (
        evaluate(policy([op for op in CASES.values() if op != name]), case)[0] == 1
    ), case
try:
    operations(policy(["unknown"]))
except ValueError:
    pass
else:
    raise AssertionError("Unsupported policy accepted")
print("PASS", len(CASES), "DOCX checks")

limited = proposal_prompt(["保留启用条款并去标记"])
assert "keep_enabled" in limited and "drop_heading" not in limited
assert "additional_operations" not in limited
assert "additional_operations" in proposal_prompt(CASES, revising=True)
previous = policy(["keep_enabled"])
change = dict(
    previous_digest="sha256:" + hashlib.sha256(previous.encode()).hexdigest(),
    diagnosis=[dict(observation="No")],
    additional_operations=["drop_disabled", "drop_heading"],
    edits=[
        dict(
            action="append",
            text="Remove the disabled clause and its exclusive heading.",
        )
    ],
)
extend_manifest(previous, change)
revised = skill_revision.revise(previous, change)
assert operations(revised) == {"keep_enabled", "drop_disabled", "drop_heading"}
assert evaluate(revised, "保留启用条款并去标记")[0] == 0
assert evaluate(revised, "禁用时删除独立标题")[0] == 0
try:
    skill_revision.revise(previous + " ", change)
except ValueError:
    pass
else:
    raise AssertionError("Stale revision accepted")
