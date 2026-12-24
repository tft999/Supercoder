"""Read-only directory. Every lookup reuses the caller's visible scope."""

from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query

import assistants
import db
import resource_discovery as discovery
from library import User, rows
from resource_identity import builtin, identity

router = APIRouter(prefix="/desk/resources")


def entries(c, user):
    _, records = discovery.collect(c, user, discovery.Query(), include_personal=True)
    for r in records:
        knowledge = r["source"] == "knowledge"
        public_only = r["action"] == "apply"
        version = None if knowledge else r["version"]
        scope = (
            "personal"
            if r.get("personal")
            else "market"
            if public_only or (not knowledge and not r["member"])
            else "space"
        )
        yield dict(
            **identity(r["resource_id"], r["source"], r["kind"], version),
            title=r["title"],
            description=r["description"][:300],
            owner=r["owner"],
            space_id=r["team"],
            scope=scope,
            number=version,
            market_number=None if knowledge else r["listed"] or None,
            listing_revision=r.get("version") if knowledge else None,
            action="apply" if public_only else "open",
            href="#" + r["route"],
        )
    for r in rows(
        c,
        """SELECT i.resource_id,s.id,s.title,v.number FROM market_skills s
         JOIN resource_identities i ON i.source='legacy' AND i.source_id=s.id
         JOIN market_versions v ON v.skill_id=s.id AND v.id=s.current_version
         WHERE s.state='live' AND NOT EXISTS(
             SELECT 1 FROM market_revocations x WHERE x.version_id=v.id)""",
    ):
        yield dict(
            **identity(r["resource_id"], "legacy", "skill", r["number"]),
            title=r["title"],
            description="",
            owner="历史技能市场",
            space_id=None,
            scope="legacy",
            number=r["number"],
            action="open",
            href="/?tab=space&skill=" + quote(r["id"], safe=""),
        )
    for r in assistants.BUILTINS:
        yield dict(
            **builtin(r),
            title=r["name"],
            owner="平台内置",
            space_id=None,
            scope="builtin",
            description=r["description"],
            number=1,
            action="template",
            href="#market/builtin/" + r["id"],
        )


@router.get("")
def catalog(
    q: str = Query("", max_length=300),
    kind: Literal["", "knowledge", "skill", "prompt", "agent", "tool"] = "",
    source: Literal["", "knowledge", "team", "legacy", "builtin"] = "",
    space_id: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(40, ge=1, le=100),
    user=User,
):
    query = q.strip().casefold()
    with db._cursor() as c:
        c.execute("BEGIN")
        matches = [
            r
            for r in entries(c, user)
            if (not kind or r["resource_type"] == kind)
            and (not source or r["source"] == source)
            and (not space_id or r["space_id"] == space_id)
            and (
                not query
                or query
                in " ".join(
                    [r["title"], r["owner"], r["description"], r["resource_id"]]
                ).casefold()
            )
        ]
    matches.sort(key=lambda r: (r["title"].casefold(), r["resource_id"]))
    return dict(items=matches[offset : offset + limit], total=len(matches))


@router.get("/{resource_id}")
def detail(resource_id: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        item = next(
            (r for r in entries(c, user) if r["resource_id"] == resource_id), None
        )
        if not item:
            raise HTTPException(404, "资源不存在或当前不可见")
        if item["source"] == "team":
            origin = c.execute(
                "SELECT template_release FROM resource_template_origins WHERE resource_id=?",
                (resource_id,),
            ).fetchone()
            if origin:
                item["template_release"] = origin[0]
        releases = []
        if item["source"] == "builtin":
            releases = [dict(number=1, release_id=item["release_id"])]
        elif item["source"] != "knowledge":
            # External users may only see the approved team release. Legacy
            # versions are public in the existing catalog, except revocations.
            releases = rows(
                c,
                """SELECT release_id,number,legacy_version_id,published_at
                FROM resource_releases WHERE resource_id=? AND revoked=0
                AND (?<>'market' OR release_id=?) ORDER BY number DESC""",
                resource_id,
                item["scope"],
                item["release_id"],
            )
        return dict(item, releases=releases)
