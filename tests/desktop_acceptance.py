"""Run independent offline checks from the repo root. Browser Python may differ from backend Python."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output" / "verification"
SUITES = {
    "backend": """skill_version_quality skill_assessment_flow skill_trials_flow skill_governance_flow quality_center_flow skill_datasets_flow project_identity_flow resource_identity_flow resource_policy_flow team_skills_flow
 team_library space_workflows capabilities_flow assistants_flow resource_discovery_flow
 space_review_flow space_ipd_flow desk_maintenance operations_flow library_catalog_flow library_resources_flow
 harness_knowledge desk_projects team mcp_create""",
    "learning": """offer_check skill_revision skill_conditions storage background_learning restart_chain
 market wiki_growth workshop""",
    "browser": """desk_navigation resource_desktop task_desktop review_desktop reader_desktop space_desktop operations_browser""",
    "dsh": "check_guard check_workspace check_knowledge",
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--browser-python", default=sys.executable)
    p.add_argument("--only", nargs="+", choices=" ".join(SUITES.values()).split())
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        PYTHONUTF8="1",
        PYTHONPATH=str(ROOT),
        LLM_PROVIDER="none",
        EMBEDDING_PROVIDER="fake",
        HF_HUB_OFFLINE="1",
    )

    def group(pair):
        engine, names = pair
        results = []
        for name in names.split():
            if args.only and name not in args.only:
                continue
            cmd = (
                ["node", f"dsh/{name}.mjs"]
                if engine == "dsh"
                else [
                    args.browser_python if engine == "browser" else sys.executable,
                    f"tests/{name}.py",
                ]
            )
            if name == "desk_navigation":
                cmd.append("--desktop-only")
            start = monotonic()
            with (OUT / (name + ".log")).open("w", encoding="utf8") as log:
                try:
                    code = subprocess.run(
                        cmd,
                        cwd=ROOT,
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=360,
                    ).returncode
                except (subprocess.TimeoutExpired, OSError) as exc:
                    print(exc, file=log)
                    code = -1
            result = dict(
                group=engine,
                name=name,
                exit=code,
                seconds=round(monotonic() - start, 1),
            )
            results.append(result)
            print("FAIL" if code else "PASS", name, result["seconds"], flush=True)
        return results

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [r for part in pool.map(group, SUITES.items()) for r in part]
    target = OUT / ("rerun.json" if args.only else "acceptance.json")
    target.write_text(json.dumps(results, indent=2), encoding="utf8")
    return int(any(r["exit"] for r in results))


if __name__ == "__main__":
    sys.exit(main())
