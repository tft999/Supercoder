"""Resource identity, release selection and access boundaries on an isolated DB."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(folder):
    import run
    import db

    client = TestClient(run.team(folder))
    auth = {}
    for u in ("lead", "dev", "admin"):
        run.add_user(
            u, role="admin" if u == "admin" else "user", password="offline-test"
        )
        auth[u] = {"Authorization": "Bearer " + db.issue_api_token(u)["token"]}

    def call(u, path="", body=None, status=200):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            json=body,
            headers=auth[u],
        )
        assert r.status_code == status, (path, r.status_code, r.text[:180])
        return r.json()

    def approve(x):
        call("admin", "/market/review/" + x["review"], dict(action="approve"))

    def get(rid, user="lead", status=200):
        return call(user, "/resources/" + rid, status=status)

    assert client.get("/desk/resources").status_code == 401
    call("lead")
    personal = next(
        x for x in call("lead", "/resources")["items"] if x["scope"] == "personal"
    )
    get(personal["resource_id"], "dev", 404)
    team = call("lead", "/spaces", dict(name="研发"))["id"]
    root = "/spaces/" + team
    lid = call("lead", root + "/libraries", dict(name="内部机密库"))["id"]
    book = call("lead", "/resources?space_id=" + team)["items"][0]["resource_id"]
    get(book, "dev", 404)
    approve(
        call(
            "lead",
            "/catalog/publish/" + lid,
            dict(title="资源A", description="公开介绍", revision=0),
        )
    )
    visible = get(book, "dev")
    assert (
        not visible["releases"]
        and visible["action"] == "apply"
        and not visible["release_id"]
    )
    assert lid not in str(visible) and "内部机密库" not in str(visible)
    assert call("dev", "/catalog?unified=true")["items"][0]["resource_id"] == book
    assert (
        call("dev", "/resources/search", dict(resource=book))["hits"][0]["resource_id"]
        == book
    )

    def draft(desc):
        return dict(
            kind="prompt",
            content=json.dumps(
                dict(
                    name="资源A",
                    description=desc,
                    template="模板私有字段",
                    phases=[],
                    tags=[],
                )
            ),
            submit=True,
        )

    call(
        "lead",
        "/skills/create/" + team,
        dict(draft("首版"), template_release="builtin_wiki@1"),
        422,
    )
    result = call(
        "lead",
        "/skills/create/" + team,
        dict(draft("首版"), template_release="builtin_policy@1"),
    )
    sid = result["id"]
    action = "/skills/" + sid + "/action"
    with db._cursor() as c:
        rid = c.execute(
            "SELECT resource_id FROM resource_identities WHERE source='team' AND source_id=?",
            (sid,),
        ).fetchone()[0]
    get(rid, status=404)
    call("lead", action, dict(action="publish", revision=1))
    get(rid, "dev", 404)
    approve(call("lead", action, dict(action="list", revision=2)))
    assert (
        get(rid)["template_release"] == "builtin_policy@1"
        and rid == result["resource_id"]
    )
    v1 = get(rid, "dev")["release_id"]
    call("lead", "/skills/" + sid + "/draft", dict(draft("仅团队可见"), revision=3))
    call("lead", action, dict(action="publish", revision=4))
    assert get(rid)["number"] == 2 and get(rid)["market_number"] == 1
    assert len(get(rid)["releases"]) == 2 and get(rid, "dev")["release_id"] == v1
    assert len(get(rid, "dev")["releases"]) == 1
    assert "仅团队可见" not in str(
        call("dev", "/resources")
    ) and "模板私有字段" not in str(get(rid))
    assert call("lead", "/skills?sid=" + sid)["resource_id"] == rid
    # A second source can have the very same raw ID and title.
    with db._cursor() as c:
        c.execute(
            "INSERT INTO market_skills VALUES(?,'资源A','vid','private_origin','live')",
            (sid,),
        )
        c.execute(
            "INSERT INTO market_versions VALUES('vid',?,7,'candidate',1,'old')", (sid,)
        )
        legacy = c.execute(
            "SELECT resource_id FROM resource_identities WHERE source='legacy' AND source_id=?",
            (sid,),
        ).fetchone()[0]
    assert len({book, legacy, rid}) == 3
    row = get(legacy)
    assert row["releases"][0][
        "legacy_version_id"
    ] == "vid" and "private_origin" not in str(row)
    result = call("dev", "/resources?q=资源A&limit=1")
    assert result["total"] == 3 and len(result["items"]) == 1
    assert call("dev", "/resources?source=legacy&kind=skill")["total"] == 1
    assert call("dev", "/resources?source=builtin&kind=tool")["total"] == 1
    db.init_db()
    db.init_db()
    assert (
        get(legacy) == row
        and get(rid, "dev")["release_id"] == v1
        and get(book, "dev") == visible
    )
    with db._cursor() as c:
        c.execute("INSERT INTO market_revocations VALUES('vid','lead','now')")
    get(legacy, status=404)
    call("lead", action, dict(action="unlist", revision=5))
    get(rid, "dev", 404)
    assert get(rid)["number"] == 2
    call(
        "lead", "/catalog/unpublish/" + lid + "/" + str(visible["listing_revision"]), {}
    )
    get(book, "dev", 404)
    assert get(book)["title"] == "内部机密库"
    print(
        "PASS stable aliases, same-ID sources, scoped releases, private metadata, pagination and revocation"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
