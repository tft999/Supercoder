"""Human-reviewed IPD closure. No collection of local work or external content."""

import json
from typing import Literal
from fastapi import APIRouter
from pydantic import Field

import db
import library_resources as res
from library import Input, User, require, rows, shared, visible, access, can_upload
from project_knowledge import _new_id
from space_ipd import profile

router = APIRouter(prefix="/desk/spaces")


class Evidence(Input):
    id: str
    version: int = Field(gt=0)


class Review(Input):
    outcome: str = Field(default="", max_length=3000)
    lessons: str = Field(default="", max_length=3000)
    followup: str = Field(default="", max_length=3000)
    items: list[Evidence] = Field(default_factory=list, max_length=40)


class Change(Input):
    action: Literal["save", "archive", "reopen"]
    revision: int
    number: int
    edit: int
    review: Review | None = None
    library: str = ""
    reason: str = Field(default="", max_length=400)


def context(c, team, user, project_id):
    shared(c, team)
    role = require(
        c.execute(
            "SELECT role FROM kb_members WHERE team=? AND username=?", (team, user)
        ).fetchone()
    )[0]
    p = require(profile(c, team, project_id), "未设置项目", 404)
    require(p["enabled"], "项目未启用", 409)
    latest = c.execute(
        "SELECT * FROM managed_reviews WHERE project_id=? ORDER BY number DESC LIMIT 1",
        (p["id"],),
    ).fetchone()
    draft = latest if latest and not latest["archived"] else None
    number = draft["number"] if draft else (latest["number"] + 1 if latest else 1)
    return p, role, draft, number


def candidates(c, team, pid):
    data = rows(
        c,
        """WITH assets AS (
        SELECT i.id,i.title name,i.kind,i.version,l.id library,l.name source,i.updated
        FROM kb_items i JOIN kb_libraries l ON l.id=i.library
        WHERE l.team=? AND NOT EXISTS(SELECT 1 FROM market_blocks WHERE kind='library' AND resource=l.id)
        UNION ALL
        SELECT s.id,s.name,s.resource_kind,s.current,'','团队发布',v.created
        FROM desk_skills s JOIN desk_skill_versions v ON v.skill=s.id AND v.version=s.current
        WHERE s.team=? AND s.current>0 AND NOT EXISTS(SELECT 1 FROM market_blocks WHERE kind='skill' AND resource=s.id)
    ), signals AS (
        SELECT resource,version,sum(category IN ('used','helpful')) positive,
          sum(state IN ('open','working') AND category NOT IN ('used','helpful')) issues
        FROM desk_feedback WHERE team=? GROUP BY resource,version
    )
    SELECT a.*,coalesce(f.positive,0) positive,coalesce(f.issues,0) issues,
       (SELECT group_concat(phase,'、') FROM managed_picks WHERE project_id=? AND resource=coalesce(nullif(a.library,''),a.id)) phases
    FROM assets a LEFT JOIN signals f ON f.resource=a.id AND f.version=a.version
    ORDER BY issues>0 DESC,positive DESC,phases IS NOT NULL DESC,a.updated DESC,a.id""",
        team,
        team,
        team,
        pid,
    )
    for a in data:
        if a["issues"]:
            a["reason"] = f"{a['issues']} 条反馈待处理，先复核再复用"
        elif a["positive"]:
            a["reason"] = f"{a['positive']} 次有用或采用反馈，建议保留为复用样例"
        elif a["phases"]:
            a["reason"] = a["phases"] + (
                "阶段推荐库中的资料，核对是否属于交付成果"
                if a["library"]
                else "阶段指定能力，建议记录适用条件"
            )
        else:
            a["reason"] = {
                "wiki": "已整理的主题，核对来源与例外",
                "doc": "核对文档是否包含可复用的经验",
            }.get(a["kind"], "团队已发布，评估是否值得跨项目复用")
    return data


@router.get("/{team}/review")
def read(team: str, project_id: str = "", user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        p, role, draft, number = context(c, team, user, project_id)
        editable = role == "lead" or (role == "member" and p["manager"] == user)
        active = p["status"] != "已归档"
        books = [
            dict(
                id=b["id"],
                name=b["name"],
                shared=bool(
                    c.execute(
                        "SELECT 1 FROM kb_grants WHERE library=?", (b["id"],)
                    ).fetchone()
                ),
            )
            for b in visible(c, user)
            if b["team"] == team and b["options"]["category"] == "document"
        ]
        archives = []
        for row in rows(
            c,
            "SELECT * FROM managed_reviews WHERE project_id=? AND archived<>'' ORDER BY number DESC",
            p["id"],
        ):
            snap = json.loads(row["snapshot"])
            archives.append(
                dict(
                    number=row["number"],
                    author=row["author"],
                    created=row["archived"],
                    review=json.loads(row["data"]),
                    **snap,
                )
            )
        return dict(
            revision=p["revision"],
            number=number,
            edit=draft["revision"] if draft else 0,
            editable=editable,
            author=draft["author"] if draft and editable else "",
            updated=draft["updated"] if draft and editable else "",
            review=json.loads(draft["data"])
            if draft and editable
            else Review().model_dump(),
            options=candidates(c, team, p["id"]) if active and editable else [],
            books=books,
            archives=archives,
        )


def deposit(c, team, lid, user, number, review, name):
    b = access(c, lid, user, ["lead"])
    require(
        b["team"] == team and b["options"]["category"] == "document",
        "请选择本空间文档库",
        422,
    )
    can_upload(b)
    title = f"{name} · 项目复盘 #{number}"
    text = f"## 目标达成与交付\n{review.outcome}\n\n## 可复用经验\n{review.lessons}\n\n## 遗留问题与后续安排\n{review.followup or '未填写'}"
    key = _new_id("doc")
    require(
        c.execute(
            "INSERT OR IGNORE INTO kb_items VALUES(?,?,'doc',?,?,'[]',1,?,?)",
            (key, lid, title, text, user, db._now()),
        ).rowcount,
        "库中已有同名复盘，请处理后再归档或不写入知识库",
        409,
    )
    res.write_metadata(
        c,
        key,
        dict(
            res.Metadata(tags=["项目复盘", name]).model_dump(),
            source="项目复盘",
            format="md",
            url="",
        ),
    )
    return key


@router.post("/{team}/review")
def change(team: str, body: Change, project_id: str = "", user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        p, role, draft, number = context(c, team, user, project_id)
        require(
            role == "lead"
            or (body.action == "save" and role == "member" and p["manager"] == user)
        )
        require(
            (body.revision, body.number, body.edit)
            == (p["revision"], number, draft["revision"] if draft else 0),
            "项目或复盘已更新，请刷新后再试",
            409,
        )
        now = db._now()
        if body.action == "reopen":
            require(p["status"] == "已归档", "项目尚未归档", 409)
            require(body.reason, "请填写重启原因", 422)
            status, action, note = "进行中", "重新开启", body.reason
        else:
            require(p["status"] != "已归档", "已归档项目不可修改", 409)
            review = require(body.review, "请提供复盘内容", 422)
            require(
                not any(
                    "\0" in t for t in (review.outcome, review.lessons, review.followup)
                ),
                "复盘包含无效字符",
                422,
            )
            available = {
                (a["id"], a["version"]): a for a in candidates(c, team, p["id"])
            }
            keys = [(i.id, i.version) for i in review.items]
            require(
                len(set(keys)) == len(keys) and set(keys) <= available.keys(),
                "成果已变化或不可用，请刷新后重新选择",
                409,
            )
            snapshot = {}
            if body.action == "archive":
                require(
                    review.outcome and review.lessons, "请补充交付结论和可复用经验", 422
                )
                doc = (
                    deposit(c, team, body.library, user, number, review, p["name"])
                    if body.library
                    else ""
                )
                snapshot = dict(
                    project=p,
                    assets=[available[k] for k in keys],
                    document=doc,
                    library=body.library,
                )
                status, action, note = (
                    "已归档",
                    "项目归档",
                    f"第 {number} 次复盘 · {len(keys)} 项成果",
                )
            c.execute(
                "INSERT OR REPLACE INTO managed_reviews VALUES(?,?,?,?,?,?,?,?)",
                (
                    p["id"],
                    number,
                    body.edit + 1,
                    user,
                    now,
                    review.model_dump_json(),
                    now if snapshot else "",
                    json.dumps(snapshot, ensure_ascii=False),
                ),
            )
            if not snapshot:
                return dict(edit=body.edit + 1, updated=now, author=user)
            c.execute("DELETE FROM managed_links WHERE project_id=?", (p["id"],))
        c.execute(
            "UPDATE managed_projects SET status=?,revision=revision+1 WHERE id=?",
            (status, p["id"]),
        )
        c.execute(
            "INSERT INTO managed_history VALUES(?,?,?,?,?,?,?,?)",
            (p["id"], p["revision"] + 1, user, now, p["phase"], status, note, action),
        )
        return dict(revision=p["revision"] + 1)
