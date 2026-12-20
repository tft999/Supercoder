from pathlib import Path
import os, sys, tempfile, time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "dsh/workshop"))
os.environ.update(
    SKILL_EMBEDDING_PROVIDER="fake",
    EMBEDDING_PROVIDER="fake",
    STAGE_CONSOLIDATION_AUTO="0",
    WIKISKILL_EVALUATOR="http_bench:evaluate",
)
from serve import build
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
    folder = Path(td)
    client = TestClient(build(folder))
    client.headers["Authorization"] = (
        "Bearer " + (folder / "workshop.identity").read_text()
    )

    def call(action, identifier=""):
        response = client.post(
            "/workshop", json=dict(action=action, preview_id=identifier)
        )
        assert response.status_code == 200, response.text
        return response.json()

    for i in range(3):
        s = call("work")
        assert s["phase"] == "preparing", s
        tid = s["current"]["id"]
        assert call("work")["current"]["id"] == tid
        for tick in range(120):
            s = call("dashboard")
            if s["phase"] != "preparing":
                break
            time.sleep(0.1)
        c = s["current"]
        assert "suggestion" in c, c
        if not i:
            old = c["preview"]["id"]
            call("reject", old)
            assert call("dashboard")["phase"] == "maintain"
            call("work", tid)
            for _ in range(120):
                s = call("dashboard")
                if s["phase"] != "preparing":
                    break
                time.sleep(0.1)
            c = s["current"]
            assert c["preview"]["id"] != old
        preview = c["preview"]["id"]
        decision = call("review", preview)
        assert decision["report"]["after"] == 4 + i, decision
        assert (
            client.post(
                "/workshop", json=dict(action="review", preview_id=preview)
            ).status_code
            == 409
        )
        print(i, decision["report"]["before"], decision["report"]["after"])
    s = call("work")
    assert s["phase"] == "finished" and all(
        v["passed"] for v in s["completed"][-1]["tests"].values()
    )
    print("PASS")
