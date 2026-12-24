"""Offline fixture or a user-selected JSON worker, one process per run."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
INPUT = ROOT.parents[1] / "demo-materials/skill-transfer/project-c"
GROUPS = ["C", "C+A", "C+A+B", "C+A+B+S2/v2"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--worker", type=Path, default=ROOT / "offline_worker.py")
    parser.add_argument("--confirm-runs", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    worker = args.worker.resolve()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    offline = worker == ROOT / "offline_worker.py"
    if not offline and args.confirm_runs != 4 * args.repeat:
        parser.error(
            f"Review model and tool costs before confirming {4 * args.repeat} runs"
        )
    if args.output and args.output.exists():
        parser.error("Choose a new output file")
    task = json.loads((INPUT / "orders.json").read_bytes())
    context = json.loads((INPUT / "context.json").read_bytes())
    expected = dict(C01=50, C02=0, C03=0, C04=0, C05=68, C06=0)
    flags = {"C03", "C06"}
    assert set(expected) == {o["id"] for o in task["orders"]}
    report = dict(
        mode="offline fixture" if offline else "external",
        repeat=args.repeat,
        worker_sha256=hashlib.sha256(worker.read_bytes()).hexdigest(),
        runs=[],
    )
    for n in range(args.repeat):
        for i, group in enumerate(GROUPS):
            packet = dict(task, context=context[:i])
            data = json.dumps(packet, sort_keys=True).encode()
            with tempfile.TemporaryDirectory() as tmp:
                start = time.perf_counter()
                proc = subprocess.run(
                    [sys.executable, "-X", "utf8", str(worker)],
                    input=data,
                    cwd=tmp,
                    capture_output=True,
                    timeout=120,
                    check=True,
                )
                elapsed = time.perf_counter() - start
            result = json.loads(proc.stdout)
            found = set(result["alerts"])
            quantities = result["quantities"]
            if set(quantities) != set(expected) or not found.issubset(expected):
                raise ValueError("Unknown or missing orders")
            passed = [
                k
                for k, v in expected.items()
                if quantities[k] == v and (k in flags) == (k in found)
            ]
            report["runs"].append(
                dict(
                    group=group,
                    iteration=n + 1,
                    sources=[x["id"] for x in packet["context"]],
                    input_sha256=hashlib.sha256(data).hexdigest(),
                    passed=passed,
                    total=len(expected),
                    missed=sorted(flags - found),
                    false_positive=sorted(found - flags),
                    seconds=round(elapsed, 4),
                    result=result,
                )
            )
            print(
                group,
                len(passed),
                "/",
                len(expected),
                "miss",
                len(flags - found),
                "false",
                len(found - flags),
                "tokens",
                result.get("tokens"),
                "corrections",
                result.get("corrections"),
                "seconds",
                round(elapsed, 4),
            )
    if offline and any(len(run["passed"]) != run["total"] for run in report["runs"]):
        raise SystemExit("Offline control failed")
    if args.output:
        with args.output.open("x", encoding="utf8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
