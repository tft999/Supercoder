"""Project choices map to trusted server implementations, never arbitrary imports."""
import os
import json
from contextlib import closing
import project_knowledge as pk

PROFILES = {"http": "dsh.workshop.http_bench:evaluate", "offer": "offer_check:evaluate"}
SUITES={"pytest":"python -m pytest -q", "npm":"npm test", "go":"go test ./..."}
CHECKS = {
    "http": dict(command="python check.py; exit $LASTEXITCODE", files=["policy.json"], label="http-work"),
}

def resolve(profile):
    if profile == "default":
        return os.getenv("WIKISKILL_EVALUATOR", "").strip()
    if profile not in PROFILES:
        raise pk.KnowledgeError("未知验证方案")
    return PROFILES[profile]

def policy(pid):
    with closing(pk._connect()) as c:
        row = c.execute("""SELECT p.options FROM project_learning_policy p
            JOIN learning_settings s ON s.consent_id=p.consent_id AND s.project_id=p.project_id
            JOIN share_members m ON m.project_id=s.project_id AND m.username=s.actor AND m.role='owner'
            WHERE p.project_id=?""",(pid,)).fetchone()
    return json.loads(row[0]) if row else {}

def evaluator(pid):
    return resolve(policy(pid).get("profile","default"))

def defaults(spec):
    if spec == PROFILES["offer"]:
        import offer_check
        return list(offer_check.CASES)
    if spec in (PROFILES["http"], "http_bench:evaluate"):
        import importlib
        return list(importlib.import_module(spec.split(":")[0]).VALIDATION)
    return []
