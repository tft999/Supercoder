"""Run a real loopback request against the shared HTTP SDK. No platform credentials."""
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2] / "dsh" / "workshop"))
from http_bench import execute

cases = {
    "A-monitor": [("monitor", 302, 0, 0)],
    "B-news": [("article", 307, 1, 0), ("article", 0, 0, 0), ("monitor", 302, 0, 0)],
    "C-site": [("article", 308, 1, 0), ("monitor", 307, 0, 0), ("article", 0, 0, 0)],
}
body = (here / "policy.json").read_text("utf-8-sig")
failed = 0
for case in cases[here.name]:
    status, result = execute(body, case)
    codes = [r["status"] for r in result["requests"]]
    print(case[0], codes, "FAIL" if status else "PASS")
    failed += status
sys.exit(int(bool(failed)))
