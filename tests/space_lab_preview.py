"""Offline smoke check of the distributable --lab demo."""

import io
import runpy
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient


def verify(app, **kwargs):
    import db

    assert kwargs["host"] == "127.0.0.1"
    with db._cursor() as c:
        team = c.execute(
            "SELECT id FROM kb_teams WHERE name='智能演化验收组'"
        ).fetchone()[0]
    client = TestClient(app)
    for user in ("lead", "reader", "dev"):
        client.headers["Authorization"] = "Bearer " + db.issue_api_token(user)["token"]
        view = client.get("/desk/spaces/" + team + "/evolution").json()
        (group,) = view["groups"]
        assert group["members"] == 2 and group["passed"] == 2
        assert bool(group.get("draft")) == (user != "reader")


if __name__ == "__main__":
    script = str(
        Path(__file__).resolve().parents[1] / "demo-materials" / "space_preview.py"
    )
    with (
        patch.object(sys, "argv", [script, "--lab"]),
        patch("uvicorn.run", side_effect=verify) as serve,
        redirect_stdout(io.StringIO()),
    ):
        try:
            runpy.run_path(script, run_name="__main__")
        except SystemExit as exc:
            assert exc.code == 0
        serve.assert_called_once()
    print("PASS offline demo seed, draft and roles")
