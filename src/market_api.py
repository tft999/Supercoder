"""Market endpoints use platform identity for release, project membership for writes."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import db
import sharing
import skill_market as market
import project_knowledge as pk
from knowledge_api import _call

router = APIRouter(dependencies=[Depends(sharing.guard)])
Kind = Literal["project_wiki", "raw"]


def admin(request):
    user = request.state.username
    if not user or db.get_user_role(user) != "admin":
        raise HTTPException(403, "仅平台管理员可审批市场提案")
    return user


class Submission(BaseModel):
    batch_id: str = Field(min_length=1, max_length=100)
    wiki: str = Field(min_length=1, max_length=4000)
    project_wiki: str = Field(default="", max_length=2000)
    raw: str = Field(default="", max_length=1500)


class Decision(BaseModel):
    approve: bool = Field(strict=True)
    digest: str
    reason: str = Field(default="", max_length=1500)


class Adoption(BaseModel):
    enable: bool = Field(strict=True)
    refs: list[Kind] = Field(default_factory=list)
    replace: str = ""


class SelectedVersion(Adoption):
    version_id: str = Field(pattern=r"^version_[a-f0-9]+$")


class Selection(BaseModel):
    choices: list[SelectedVersion] = Field(min_length=1, max_length=20)


@router.post("/projects/{project_id}/market/adopt")
def adopt(project_id: str, body: Selection, request: Request):
    return _call(
        market.bind_group,
        project_id,
        sharing.require(request, "owner", "reviewer"),
        body.choices,
    )


class Source(BaseModel):
    version_id: str
    kind: Kind


class Rule(BaseModel):
    revision: int = Field(ge=0)
    sources: list[Source] = Field(max_length=100)
    rule: str = Field(max_length=2000)
    confirmed: Literal[True]


@router.post("/projects/{project_id}/market/rule")
def set_rule(project_id: str, body: Rule, request: Request):
    return _call(
        market.set_rule, project_id, body, sharing.require(request, "owner", "reviewer")
    )


@router.post("/projects/{project_id}/market/drop")
def drop(project_id: str, body: Source, request: Request):
    return _call(
        market.drop, project_id, body, sharing.require(request, "owner", "reviewer")
    )


class Citation(BaseModel):
    page_id: str
    revision: int
    kind: Kind


class Revision(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    revision: int


class Propose(BaseModel):
    task_id: str
    cases: list[str] = Field(min_length=1, max_length=100)
    consent: bool = Field(strict=True)
    request_id: str = Field(min_length=1, max_length=100)


@router.get("/workspace/inbox")
def inbox(request: Request):
    import workspace_inbox

    if not request.state.username:
        raise HTTPException(401, "请先登录")
    return _call(workspace_inbox.inbox, request.state.username)


@router.get("/projects/{project_id}/work-review")
def work_review_report(project_id: str, request: Request):
    import work_review

    sharing.require(request, "owner", "reviewer")
    return _call(work_review.report, project_id)


@router.get("/market/skills")
def browse(request: Request):
    return _call(market.catalog, request.state.username)


@router.get("/admin/skill-reviews")
def pending(request: Request):
    admin(request)
    return _call(market.queue)


@router.post("/admin/skill-reviews/{item}/decision")
def decide(item: str, body: Decision, request: Request):
    return _call(market.decide, item, admin(request), body)


@router.post("/admin/skills/{sid}/wiki")
def edit_wiki(sid: str, body: Revision, request: Request):
    return _call(market.revise, sid, admin(request), body.text, body.revision)


@router.get("/projects/{project_id}/market")
def project(project_id: str, request: Request):
    sharing.require(request, "owner", "reviewer", "member")
    return _call(market.project_state, project_id)


@router.post("/projects/{project_id}/market/submit/{candidate_id}")
def submit(project_id: str, candidate_id: str, body: Submission, request: Request):
    return _call(
        market.submit, project_id, candidate_id, sharing.require(request, "owner"), body
    )


@router.get("/projects/{project_id}/market/discover")
def discover(project_id: str, request: Request, query: str = ""):
    sharing.require(request, "owner", "reviewer", "member")
    return _call(market.discover, project_id, query)


@router.post("/projects/{project_id}/market/{vid}/bind")
def bind(project_id: str, vid: str, body: Adoption, request: Request):
    return _call(
        market.bind,
        project_id,
        vid,
        sharing.require(request, "owner", "reviewer"),
        body,
    )


class Rollback(BaseModel):
    replace: str = Field(pattern=r"^version_[a-f0-9]+$")


@router.post("/projects/{project_id}/market/{vid}/rollback")
def rollback(project_id: str, vid: str, body: Rollback, request: Request):
    return _call(
        market.bind,
        project_id,
        vid,
        sharing.require(request, "owner", "reviewer"),
        Adoption(enable=True, replace=body.replace),
        rollback=True,
    )


@router.post("/projects/{project_id}/market/{vid}/revoke")
def revoke(project_id: str, vid: str, request: Request):
    return _call(market.revoke, project_id, vid, sharing.require(request, "owner"))


@router.post("/projects/{project_id}/market/{vid}/cite")
def cite(project_id: str, vid: str, body: Citation, request: Request):
    return _call(
        market.cite,
        project_id,
        body.page_id,
        vid,
        body.kind,
        body.revision,
        sharing.require(request, "owner", "reviewer"),
    )


@router.post("/projects/{project_id}/market/propose")
def propose(project_id: str, body: Propose, request: Request):
    from skill_batches import generate

    return _call(
        generate, project_id, sharing.require(request, "owner", "reviewer"), body
    )


class TopicProposal(BaseModel):
    topic: str = Field(min_length=1, max_length=100)
    body: str = Field(min_length=1, max_length=6000)
    version_id: str
    base_revision: int = Field(ge=0)
    evidence: list[str] = Field(min_length=1, max_length=80)
    confirmed: Literal[True]


class TopicDecision(BaseModel):
    approve: bool = Field(strict=True)
    reason: str = Field(default="", max_length=1000)


@router.get("/skills/{sid}/space")
def skill_space_view(sid: str, request: Request):
    import skill_space

    user = request.state.username
    return _call(skill_space.space, sid, user, db.get_user_role(user) == "admin")


@router.post("/skills/{sid}/notes")
def propose_topic(sid: str, body: TopicProposal, request: Request):
    import skill_space

    return _call(skill_space.propose, sid, request.state.username, body)


@router.post("/admin/skills/{sid}/notes/{key}")
def decide_topic(sid: str, key: str, body: TopicDecision, request: Request):
    import skill_space

    return _call(skill_space.decide, sid, key, admin(request), body)


@router.get("/projects/{project_id}/raw/{raw_id}")
def read_project_source(project_id: str, raw_id: str, request: Request):
    from contextlib import closing
    import wiki_evolution

    sharing.require(request, "owner", "reviewer")
    with closing(pk._connect()) as con:
        row = con.execute(
            "SELECT * FROM raw_sources WHERE project_id=? AND id=?",
            (project_id, raw_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "资料不存在")
        return _call(wiki_evolution.read_source, row)


class SkillExample(BaseModel):
    version_id: str
    raw_ids: list[str] = Field(min_length=1, max_length=50)
    category: Literal["案例", "反例", "适用边界"]


@router.post("/projects/{project_id}/skill-examples")
def link_example(project_id: str, body: SkillExample, request: Request):
    import skill_space

    return _call(
        skill_space.associate,
        project_id,
        sharing.require(request, "owner", "reviewer"),
        body,
    )


class SkillLearning(BaseModel):
    enabled: bool = Field(strict=True)
    include_history: bool = Field(default=False, strict=True)


@router.post("/projects/{project_id}/skill-learning")
def configure_skill_learning(project_id: str, body: SkillLearning, request: Request):
    import skill_maintainer
    import learning

    actor = sharing.require(request, "owner")
    _call(
        skill_maintainer.configure,
        project_id,
        actor,
        body.enabled,
        body.include_history,
    )
    return _call(learning.status, project_id)
