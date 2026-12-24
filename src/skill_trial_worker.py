"""One bounded execution of a trusted, server-configured Skill evaluator."""
import contextlib
import json
import sys


def evaluate(request):
    import wiki_skill_loop as loop

    evaluator = loop._load_evaluator(request["evaluator"])
    rows = []
    for case in request["cases"]:
        row = {}
        for arm, files in request["arms"].items():
            try:
                value = dict(files) if request["packages"] else files.get("SKILL.md", "")
                code, _ = loop._run_evaluator(evaluator, value, case)
                row[arm] = code == 0
            except Exception:
                # Never propagate evaluator output, test inputs or exception text.
                row[arm] = None
        rows.append(row)
    return rows


if __name__ == "__main__":
    with contextlib.redirect_stdout(sys.stderr):
        results = evaluate(json.load(sys.stdin))
    print(json.dumps(results))
