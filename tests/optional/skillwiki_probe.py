"""Run with the Supercoder Python and the path to the upstream checkout. No database or network."""

from pathlib import Path
import sys
import json
import hashlib

if len(sys.argv) != 2:
    raise SystemExit("Pass the SkillWiki checkout root as the only argument.")

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(root / "src"),
    str(root / "tests"),
    str(Path(sys.argv[1]) / "skillwiki"),
]


def main():
    import lab_drafts
    import skill_review
    import team_skills
    from space_lab_model import GOOD
    from skillwiki.layers.skill_governance.evidence_gate import decide_evidence_gate
    from skillwiki.layers.skill_runtime.verifier import evaluate_verifier_specs

    # Synthetic observations and evaluation metadata, not a replay of the skill.
    md = lab_drafts.render(json.dumps(GOOD), [dict(id="E1", result="passed")])
    name, _ = team_skills.parse(md)
    rule = [dict(type="json_equals", path="output.name", value=name)]
    for actual, expected in [(name, True), ("different", False)]:
        result = evaluate_verifier_specs(rule, dict(name=actual))
        assert result.passed == expected
        print("parsed draft name check", actual, result.passed)
    digest = hashlib.sha256(md.encode()).hexdigest()
    scope = dict(
        environment_fingerprint="fixture",
        verifier_version="rules-v1",
        source_snapshot="fixture-v1",
    )
    manifest = dict(
        content_hash=dict(value=digest),
        contract_version="v1",
        required_U=[["task", "case"]],
        **scope,
    )
    run = dict(
        run_id="r",
        artifact_hash=digest,
        task_id="task",
        input_ref="case",
        status="passed",
        evidence_path="fixture/1",
        evidence_spans=[dict(passed=True)],
        **scope,
    )
    evaluation = dict(
        trace_ids=["r"],
        artifact_hash=digest,
        result="pass",
        applicability=dict(contract_version="v1", **scope),
    )
    for label, changes, expected in [
        ("complete", {}, "accept"),
        ("different artifact", dict(artifact_hash="other"), "reject"),
        ("timeout", dict(status="timeout"), "defer"),
        ("environment changed", dict(environment_fingerprint="new"), "defer"),
        ("different input", dict(input_ref="unknown"), "defer"),
        ("failed case", dict(status="failed", failure_class="skill"), "reject"),
    ]:
        outcome = decide_evidence_gate(manifest, [dict(run, **changes)], evaluation)
        print(label, outcome.decision)
        assert outcome.decision == expected
    for label, change in [
        ("parent", {"parent_hash": "prior"}),
        ("incomplete", {"required_U": [["task", "case"], ["task", "other"]]}),
    ]:
        outcome = decide_evidence_gate(dict(manifest, **change), [run], evaluation)
        assert outcome.decision == "defer"
        print(label, outcome.decision)
    report = dict(improved=False, revalidated=False, regressions=[], gained=[])
    skill_review.summarize(
        report, {}, dict(fixed=[dict(case="case", baseline=True, candidate=True)])
    )
    assert not report["eligible"]
    print(
        "unchanged baseline: Supercoder eligible",
        report["eligible"],
        "SkillWiki evidence",
        decide_evidence_gate(manifest, [run], evaluation).decision,
    )


if __name__ == "__main__":
    main()
