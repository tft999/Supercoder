"""Version-aware environment overrides, separate from workspace recommendations."""

import json
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

import db
import resource_policy as policy
import space_model
import team_skills
from library import Input, User, require, visible

router = APIRouter(prefix="/desk/environments")


class Choice(Input):
    resource_id: str
    mode: Literal["inherit", "off", "pin"]
    version: int = Field(default=0, ge=0)
    revision: int
    expected: int | None = Field(ge=0)


@router.get("/{environment_id}/resources")
def preview(environment_id: str, user=User, inspect_resource: str = ""):
    with db._cursor() as c:
        c.execute("BEGIN")
        selected = {r["id"]: r for r in policy.resolved(c, user, environment_id)}
        overrides = policy.overrides(c, environment_id)
        visible_books = visible(c, user)
        books = space_model.scoped(c, user, visible_books, environment_id)
        resources = []
        for row in policy.offered(c, user):
            if (
                row["kind"] == "agent"
                and json.loads(row["config"]).get("runtime") == "wiki"
            ):
                continue
            sid = row["id"]
            pick = selected.get(sid)
            version = pick["version"] if pick else None
            override = overrides.get(sid)
            origin = pick["origin"] if pick else ("off" if override == 0 else "none")
            resources.append(
                dict(
                    resource_id=row["resource_id"],
                    id=sid,
                    kind=row["kind"],
                    name=row["name"],
                    owner=row["owner"],
                    revision=row["revision"],
                    offered=row["version"],
                    version=version,
                    origin=origin,
                    override=override,
                    status=pick["status"] if pick else "inactive",
                )
            )
            if row["resource_id"] == inspect_resource:
                resources[-1]["pin_preview"] = pin_preview(
                    c, user, row, selected, overrides, visible_books, books
                )
        return dict(
            environment_id=environment_id,
            change_preview=True,
            resources=resources,
            knowledge=[
                dict(resource_id=b["resource_id"], id=b["id"], name=b["name"])
                for b in books
            ],
        )


def pin_preview(c, user, row, selected, overrides, visible_books, books):
    """Describe the offered version only, using the same snapshot as the edit token."""
    dependencies = []
    if row["kind"] == "agent":
        import assistants

        scoped = {book["id"] for book in books}
        shared = {
            book["id"]: dict(book, selected=book["id"] in scoped)
            for book in visible_books
            if book["kind"] == "shared"
        }
        for dep in assistants.dependencies(
            c,
            user,
            row["id"],
            row["version"],
            json.loads(row["config"]),
            books=shared,
            overrides=overrides,
        ):
            # Hidden dependencies explain the block without revealing their IDs.
            dependencies.append(
                {k: dep[k] for k in ("status", "kind", "name", "version") if k in dep}
            )
    affected = []
    for agent, version in c.execute(
        "SELECT agent,version FROM assistant_pins WHERE resource=? AND pinned<>?",
        (row["id"], row["version"]),
    ):
        pick = selected.get(agent)
        if pick and pick["version"] == version and pick["status"] == "ready":
            affected.append(pick["name"])
    return dict(dependencies=dependencies, affected=affected)


class ConfirmedChoice(Choice):
    impact: dict | None = None


def snapshot(c, user, environment_id, resource_id):
    selected = policy.resolved(c, user, environment_id)
    default = c.execute(
        "SELECT resource,version FROM desk_assistant_defaults WHERE context=?",
        (environment_id,),
    ).fetchone()
    agents = {}
    effective = None
    for item in selected:
        if item["resource_id"] == resource_id:
            effective = dict(
                version=item["version"], origin=item["origin"], status=item["status"]
            )
        if item["kind"] == "agent":
            agents[item["id"]] = dict(
                name=item["name"],
                version=item["version"],
                status=item["status"],
                default=bool(
                    default and tuple(default) == (item["id"], item["version"])
                ),
            )
    return effective, agents


def change_with_impact(c, user, environment_id, body):
    space_model.environment(c, user, environment_id)
    before, old = snapshot(c, user, environment_id, body.resource_id)
    result = apply_choice(c, user, environment_id, body)
    after, new = snapshot(c, user, environment_id, body.resource_id)
    changes = [
        dict(before=old.get(k), after=new.get(k))
        for k in sorted(old.keys() | new.keys())
        if old.get(k) != new.get(k)
    ]
    return result, dict(before=before, after=after, agents=changes)


@router.post("/{environment_id}/resources/preview")
def preview_change(environment_id: str, body: Choice, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            _, impact = change_with_impact(c, user, environment_id, body)
            return impact
        finally:
            c.rollback()


@router.post("/{environment_id}/resources")
def configure(environment_id: str, body: ConfirmedChoice, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        if body.impact is None:
            return apply_choice(c, user, environment_id, body)
        result, impact = change_with_impact(c, user, environment_id, body)
        require(impact == body.impact, "环境或助手依赖已变化，请重新预览", 409)
        return result


def apply_choice(c, user, environment_id, body):
    space_model.environment(c, user, environment_id)
    item = require(
        policy.offered(c, user, resource_id=body.resource_id), "资源不可用", 404
    )[0]
    require(
        item["kind"] != "agent" or json.loads(item["config"]).get("runtime") != "wiki",
        "请在空间配置维护助手",
        409,
    )
    sid = item["id"]
    old = policy.overrides(c, environment_id).get(sid)
    require(
        item["revision"] == body.revision and old == body.expected,
        "版本或环境配置已变化，请刷新",
        409,
    )
    if body.mode == "pin":
        require(body.version, "请选择固定版本", 422)
        # A member can retain an older effective release but cannot adopt
        # arbitrary historical content from the audit trail.
        existing = policy.enabled(c, user, environment_id, sid=sid)
        retained = bool(existing and existing[0]["version"] == body.version)
        team_skills.validate_enable(
            c,
            user,
            sid,
            body.version,
            offer=not retained,
            environment=environment_id,
        )
    else:
        require(not body.version, "停用和继承不接受版本号", 422)
    if body.mode == "inherit":
        c.execute(
            "DELETE FROM environment_choices WHERE context=? AND skill=?",
            (environment_id, sid),
        )
    else:
        c.execute(
            "INSERT OR REPLACE INTO environment_choices VALUES(?,?,?)",
            (environment_id, sid, body.version),
        )
    effective = policy.enabled(c, user, environment_id, sid=sid)
    version = effective[0]["version"] if effective else None
    c.execute(
        "DELETE FROM desk_assistant_defaults WHERE context=? AND resource=? AND version IS NOT ?",
        (environment_id, sid, version),
    )
    return dict(
        resource_id=body.resource_id, environment_id=environment_id, version=version
    )
