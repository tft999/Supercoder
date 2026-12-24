"""FastAPI routes for the project working knowledge space (MVP)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Depends, Request
from typing import Literal
import sharing
import reuse_feedback
import evidence_upload
import task_trace
import task_record
import task_digest
from pydantic import BaseModel, Field

import project_knowledge as pk

router = APIRouter(dependencies=[Depends(sharing.guard)])
router.include_router(sharing.router)
router.include_router(reuse_feedback.router)


class NewProject(BaseModel):
    name: str
    owner: str
    unique_for_owner: bool = False
    description: str = ""
    project_type: str = "ai_capability"
    process_template: str = "team_v1"


class NewTask(BaseModel):
    title: str
    description: str = ""
    owner: str = ""
    agent_session_id: str = ""
    knowledge_mode: Literal["wiki", "skills","auto"] = "wiki"


class TaskComplete(BaseModel):
    outcome: str
    summary: str = ""


class RawInput(BaseModel):
    source_type: str
    content: str
    filename: str = ""
    task_id: str = ""
    actor: str = ""
    via_agent: str = "dsh"
    authority_level: str = ""
    source_version: str = ""
    summary: str = ""
    redaction_status: str = "unreviewed"


class WikiPageInput(BaseModel):
    title: str
    kind: str
    body: str
    source_refs: list[str] = Field(default_factory=list)
    memory_scope: str = "long_term"
    authority: str = "project"
    authority_ref: str = ""
    status: str = "draft"
    confidence: str = "medium"
    valid_until: str | None = None
    supersedes: str | None = None
    owner: str = ""
    topic_key: str = ""
    llm_type: str | None = None
    up: str = ""
    tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    access: str = "team"
    edges: dict = Field(default_factory=dict)
    derived_from: list[str] = Field(default_factory=list)
    decided_at: str | None = None
    actor: str = ""
    via_agent: str = ""


class WikiPageUpdate(BaseModel):
    title: str | None = None
    body: str | None = None
    kind: str | None = None
    source_refs: list[str] | None = None
    memory_scope: str | None = None
    authority: str | None = None
    authority_ref: str | None = None
    status: str | None = None
    confidence: str | None = None
    valid_until: str | None = None
    supersedes: str | None = None
    owner: str | None = None
    topic_key: str | None = None
    llm_type: str | None = None
    up: str | None = None
    tags: list[str] | None = None
    aliases: list[str] | None = None
    access: str | None = None
    edges: dict | None = None
    base_revision: int | None = Field(default=None, strict=True, ge=0)
    derived_from: list[str] | None = None
    decided_at: str | None = None
    actor: str = ""
    via_agent: str = ""


class QueryInput(BaseModel):
    shared_mode: Literal["off","auto","include"] = "off"
    query: str
    task_id: str = ""
    k: int = 8
    include_cross_cutting: bool = True
    trigger: str = "explicit"
    session_id: str = ""
    actor: str = ""
    via_agent: str = ""
    record: bool = True
    chain_id: str = ""
    hop: int = 0
    parent_receipt_id: str = ""
    reasoning_note: str = ""
    action: str = "search"
    viewer: str = ""
    role: str = ""


class MemberInput(BaseModel):
    username: str
    display_name: str = ""
    role: str = "employee"
    actor: str = ""


class RoleUpdate(BaseModel):
    role: str
    actor: str = ""


class ReviewInput(BaseModel):
    base_revision: int | None = Field(default=None, strict=True, ge=0)
    decision: str
    reviewer: str
    comment: str = ""


class GlossaryInput(BaseModel):
    term: str
    definition: str = ""
    owner: str = ""
    source_page_id: str = ""
    actor: str = ""


class QuestionInput(BaseModel):
    question: str
    context: str = ""
    owner: str = ""
    actor: str = ""


class QuestionResolve(BaseModel):
    page_id: str = ""
    note: str = ""
    actor: str = ""


class TemplateInput(BaseModel):
    name: str
    kind: str = "base"
    schema_docs: list[str] | None = None
    actor: str = ""


class InstantiateInput(BaseModel):
    template_id: str
    name: str
    owner: str = ""
    description: str = ""
    tier: str = "variant"
    actor: str = ""


class OverlayInput(BaseModel):
    agent: str
    role: str = ""
    notes: str = ""
    actor: str = ""


class ExpertiseInput(BaseModel):
    tags: list[str] = Field(default_factory=list)
    actor: str = ""


class ConfirmFeedback(BaseModel):
    task_id: str
    confirmed_by: str
    confirmed: bool = False
    via_agent: str = "web"


class FeedbackInput(BaseModel):
    project_id: str = ""
    outcome: str
    diagnosis: str = ""
    receipt_ids: list[str] = Field(default_factory=list)
    page_ids: list[str] = Field(default_factory=list)
    source: str = "human"


class UsedPagesInput(BaseModel):
    project_id: str = ""
    page_ids: list[str] = Field(default_factory=list)


class ChainStart(BaseModel):
    question: str
    task_id: str = ""
    session_id: str = ""
    budget: int = 15


class ChainFinish(BaseModel):
    decision: str = "sufficient"
    note: str = ""


class ReadInput(BaseModel):
    page_ids: list[str] = Field(default_factory=list)
    chain_id: str = ""
    hop: int = 0
    note: str = ""
    task_id: str = ""
    actor: str = ""
    via_agent: str = "dsh"


class FollowInput(BaseModel):
    page_id: str
    edge_types: list[str] = Field(default_factory=list)
    direction: str = "out"
    chain_id: str = ""
    hop: int = 0
    note: str = ""
    task_id: str = ""
    actor: str = ""
    via_agent: str = "dsh"


class GapCloseInput(BaseModel):
    status: str = "addressed"
    closed_by: list[str] = Field(default_factory=list)
    note: str = ""


class DigestInput(BaseModel):
    task_id: str
    raw_ids: list[str] = Field(default_factory=list)
    proposal: dict | None = None
    dry_run: bool = True
    mode: str = "agent_assisted"


class DigestComplete(BaseModel):
    summary: str = ""
    auto_consolidate: bool | None = None
    dry_run: bool = False
    actor: str = ""
    via_agent: str = "dsh"
    confirmed_by: str = ""
    confirmation_note: str = ""


class DigestConsolidate(BaseModel):
    proposal: dict | None = None
    auto: bool = True
    dry_run: bool = False
    actor: str = ""
    via_agent: str = "dsh"
    confirmed_by: str = ""
    confirmation_note: str = ""


class CandidateInput(BaseModel):
    page_ids: list[str]
    target_resource_type: str
    title: str
    abstract: str = ""
    scope: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    proposed_by: str = ""
    skill_body: str = Field(default="", max_length=32000)
    validation_cases: list[str] = Field(default_factory=list, max_length=100)


class CandidateReview(BaseModel):
    action: str
    reviewer: str
    comment: str = ""
    validation_task_id: str = ""


class SkillProposeInput(BaseModel):
    task_id: str
    consent: bool = False
    validation_cases: list[str] = Field(default_factory=list, max_length=100)


class ReviewOptions(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    dynamic: bool = False
    scenarios: int = Field(default=3, ge=1, le=5)
    repeat: bool = False
    agent: bool = False


class SkillValidateInput(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    confirmed: bool = False
    options: ReviewOptions | None = None


class SchemaUpdate(BaseModel):
    content: str
    updated_by: str = ""
    changelog: str = ""


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except pk.MissingRevision as exc:
        raise HTTPException(status_code=428, detail=str(exc)) from exc
    except pk.RevisionConflict:
        raise
    except pk.Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except pk.Forbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except pk.NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except pk.KnowledgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post('/projects', status_code=201)
def create_project(body: NewProject, request: Request):
    user = request.state.username
    return _call(pk.create_project, body.name, user or body.owner, body.description,
                 body.project_type, body.process_template, protected=bool(user),
                 unique_for_owner=body.unique_for_owner)


@router.get('/projects')
def list_projects(request: Request):
    return sharing.visible_projects(request.state.username)


@router.get('/projects/{project_id}')
def get_project(project_id: str):
    return _call(pk.get_project, project_id)


@router.get('/projects/{project_id}/digest/packet')
def digest_packet(project_id: str, summary: str = ""):
    return _call(pk.stage_memory_packet, project_id, completion_summary=summary)


@router.get('/projects/{project_id}/knowledge-space')
def knowledge_space(project_id: str):
    return _call(pk.get_project, project_id)["knowledge_space"]


@router.get('/projects/{project_id}/knowledge-space/schema')
def get_schema(project_id: str):
    return _call(pk.list_schema_documents, project_id)


@router.post('/projects/{project_id}/knowledge-space/schema/{doc_type}')
def update_schema(project_id: str, doc_type: str, body: SchemaUpdate):
    return _call(pk.update_schema_document, project_id, doc_type, body.content,
                 updated_by=body.updated_by, changelog=body.changelog)


@router.get('/projects/{project_id}/knowledge-space/schema/{doc_type}/versions')
def get_schema_versions(project_id: str, doc_type: str):
    return _call(pk.schema_history, project_id, doc_type)


@router.post('/projects/{project_id}/tasks', status_code=201)
def create_task(project_id: str, body: NewTask, request: Request):
    if request.state.member=="member":
        body.owner=request.state.username
    return _call(pk.create_task, project_id, body.title, body.description,
                 body.owner, body.agent_session_id, knowledge_mode=body.knowledge_mode)


@router.get('/projects/{project_id}/tasks')
def list_tasks(project_id: str, request: Request):
    tasks=_call(pk.list_tasks, project_id)
    if request.state.member=="member":
        return [t for t in tasks if t["owner"]==request.state.username]
    return tasks


class TraceEvent(BaseModel):
    phase: Literal["","baseline","attempt","final","regression"] = ""
    patch_digest: str = Field(default="", max_length=64)
    required_checks: list[str] = Field(default_factory=list, max_length=100)
    skill_id: str = Field(default="", max_length=100)
    skill_digest: str = Field(default="", max_length=71)
    run_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    seq: int = Field(ge=0, le=2147483647)
    kind: str
    content: str = Field(max_length=131072)
    exit_code: int | None = Field(default=None, ge=-2147483648, le=4294967295)
    tool: str = Field(default="", max_length=120)
    truncated: bool = False


@router.post('/projects/{project_id}/tasks/{task_id}/events')
def append_event(project_id: str, task_id: str, body: TraceEvent, request: Request):
    return _call(task_trace.append, project_id, task_id, request.state.username, **body.model_dump())


@router.get('/projects/{project_id}/tasks/{task_id}/record')
def get_task_record(project_id: str, task_id: str, request: Request):
    sharing.require(request, "owner", "member", "reviewer")
    return _call(task_record.get, project_id, task_id)


@router.get('/projects/{project_id}/tasks/{task_id}/trace')
def get_task_trace(project_id: str, task_id: str):
    return _call(task_trace.get, project_id, task_id)


@router.get('/projects/{project_id}/tasks/{task_id}/events/{raw_id}')
def task_evidence(project_id: str, task_id: str, raw_id: str, request: Request):
    from contextlib import closing
    import wiki_evolution
    sharing.require(request, "owner", "reviewer")
    with closing(pk._connect()) as con:
        row = con.execute("""SELECT r.* FROM task_events e JOIN raw_sources r
            ON e.raw_id=r.id AND e.task_id=r.task_id
            WHERE r.project_id=? AND r.task_id=? AND r.id=?""",
            (project_id, task_id, raw_id)).fetchone()
    if not row:
        raise HTTPException(404, "任务证据不存在")
    return _call(wiki_evolution.read_source, row)


class TaskPreview(BaseModel):
    proposal: dict | None = None
    use_model: bool = False
    include_team_wiki: bool = False


class TaskDecision(BaseModel):
    approve: bool
    confirmed_by: str
    reason: str = Field(default="", max_length=1500)


@router.post('/projects/{project_id}/tasks/{task_id}/digest/preview')
def preview_task_digest(project_id: str, task_id: str, body: TaskPreview, request: Request):
    user = sharing.require(request, "owner", "member", "reviewer")
    if (body.proposal is None) != body.use_model:
        raise HTTPException(400, "请选择手工提案或明确启用模型")
    return _call(task_digest.preview, project_id, task_id, user, body.proposal,
                 include_team_wiki=body.include_team_wiki)


@router.get('/projects/{project_id}/tasks/{task_id}/digest')
def task_digest_history(project_id: str, task_id: str, request: Request):
    sharing.require(request, "owner", "member", "reviewer")
    return _call(task_digest.history, project_id, task_id)


@router.post('/projects/{project_id}/tasks/{task_id}/digest/{proposal_id}/decision')
def decide_task_digest(project_id: str, task_id: str, proposal_id: str, body: TaskDecision, request: Request):
    user = sharing.require(request, "owner", "reviewer")
    if user != body.confirmed_by:
        raise HTTPException(403, "请用当前身份确认")
    return _call(task_digest.decide, project_id, task_id, proposal_id, user, body.approve, body.reason)


@router.post('/tasks/{task_id}/complete')
def complete_task(task_id: str, body: TaskComplete):
    return _call(pk.complete_task, task_id, body.outcome, body.summary)


@router.post('/projects/{project_id}/digest/complete')
def complete_digest(project_id: str, body: DigestComplete):
    return _call(pk.complete_stage, project_id, summary=body.summary,
                 auto=body.auto_consolidate, dry_run=body.dry_run,
                 actor=body.actor, via_agent=body.via_agent,
                 confirmed_by=body.confirmed_by,
                 confirmation_note=body.confirmation_note)




@router.post('/projects/{project_id}/digest/consolidate')
def consolidate_digest(project_id: str, body: DigestConsolidate):
    return _call(pk.consolidate_stage, project_id, proposal=body.proposal,
                 auto=body.auto, dry_run=body.dry_run,
                 actor=body.actor, via_agent=body.via_agent,
                 confirmed_by=body.confirmed_by,
                 confirmation_note=body.confirmation_note)


@router.get('/projects/{project_id}/digest/view')
def digest_view(project_id: str, run_id: str = "", format: str = "json"):
    """整理展示页数据：默认 JSON（含 markdown 与 html），format=html 直接返回网页。"""
    import stage_memory_render

    model = _call(pk.stage_memory_view_model, project_id, run_id=run_id)
    html_text = stage_memory_render.render_html(model)
    if (format or "json").lower() == "html":
        from fastapi.responses import HTMLResponse
        return HTMLResponse(html_text)
    return {"markdown": stage_memory_render.render_markdown(model),
            "html": html_text, "model": model}




@router.get('/projects/{project_id}/consolidations')
def consolidations(project_id: str):
    return _call(pk.list_stage_consolidations, project_id)


@router.post('/projects/{project_id}/evidence/upload')
def upload_evidence(project_id: str, body: evidence_upload.Upload, request: Request):
    return _call(evidence_upload.upload,project_id,request.state.username,body)


@router.post('/projects/{project_id}/raw', status_code=201)
def add_raw(project_id: str, body: RawInput):
    return _call(
        pk.add_raw_source, project_id, body.source_type, body.content,
        filename=body.filename, task_id=body.task_id,
        actor=body.actor, via_agent=body.via_agent,
        authority_level=body.authority_level, source_version=body.source_version,
        summary=body.summary, redaction_status=body.redaction_status,
    )


@router.get('/projects/{project_id}/raw')
def list_raw(project_id: str, request: Request):
    if request.state.member=="member":
        raise HTTPException(403,"项目原始证据仅供负责人和审核人查阅")
    return _call(pk.list_raw_sources, project_id)


@router.post('/projects/{project_id}/wiki/pages', status_code=201)
def create_page(project_id: str, body: WikiPageInput):
    return _call(pk.create_wiki_page, project_id, **body.model_dump())


@router.put('/projects/{project_id}/wiki/pages/{page_id}')
def update_page(project_id: str, page_id: str, body: WikiPageUpdate, request: Request):
    if request.state.member:
        body.actor = request.state.username
    page = _call(pk.get_wiki_page, page_id, viewer=request.state.username)
    if page["project_id"] != project_id:
        raise HTTPException(status_code=404, detail="page not found in project")
    return _call(pk.update_wiki_page, page_id, **body.model_dump())


@router.get('/projects/{project_id}/wiki/index')
def wiki_index(project_id: str):
    return {"text": _call(pk.wiki_index_text, project_id)}


@router.get('/projects/{project_id}/wiki/log')
def wiki_log(project_id: str):
    return _call(pk.wiki_log_text, project_id)


@router.get('/projects/{project_id}/wiki/pages')
def list_pages(project_id: str, request: Request, viewer: str = ""):
    viewer = request.state.username or viewer
    pages = _call(pk.list_wiki_pages, project_id, viewer=viewer)
    if request.state.member:
        import wiki_evolution
        wiki_evolution.annotate(project_id, pages)
    for page in pages:
        page["inspectable"] = bool(request.state.member)
    return pages


@router.get('/projects/{project_id}/wiki/pages/{page_id}')
def get_page(project_id: str, page_id: str, request: Request, viewer: str = ""):
    viewer = request.state.username or viewer
    page = _call(pk.get_wiki_page, page_id, viewer=viewer)
    if page["project_id"] != project_id:
        raise HTTPException(status_code=404, detail="page not found in project")
    return page


@router.get('/members')
def list_members():
    return _call(pk.list_members)


@router.get('/projects/{project_id}/members')
def list_members_project(project_id: str):
    return _call(pk.list_members)


@router.get('/projects/{project_id}/review-queue')
def review_queue(project_id: str, viewer: str = ""):
    return _call(pk.list_review_queue, project_id, viewer=viewer)


@router.get('/projects/{project_id}/wiki/pages/{page_id}/evolution')
def page_evolution(project_id: str, page_id: str, request: Request, raw_id: str = ""):
    import wiki_evolution
    user = sharing.require(request, "owner", "member", "reviewer")
    return _call(wiki_evolution.inspect, project_id, page_id, user, raw_id)


@router.get('/projects/{project_id}/wiki/pages/{page_id}/verification')
def verification(project_id: str, page_id: str):
    return _call(pk.verification_checks, project_id, page_id)


@router.post('/projects/{project_id}/wiki/pages/{page_id}/review')
def review_page(project_id: str, page_id: str, body: ReviewInput, request: Request):
    body.reviewer = sharing.require(request, "owner", "reviewer")
    return _call(pk.review_page, project_id, page_id, decision=body.decision,
                 reviewer=body.reviewer, comment=body.comment, base_revision=body.base_revision)


@router.post('/members', status_code=201)
def add_member(body: MemberInput, request: Request):
    body.actor = request.state.username
    return _call(pk.add_member, body.username, display_name=body.display_name,
                 role=body.role, actor=body.actor)


@router.put('/members/{username}')
def set_member_role(username: str, body: RoleUpdate, request: Request):
    body.actor = request.state.username
    return _call(pk.set_member_role, username, body.role, actor=body.actor)


@router.post('/members/{username}/expertise')
def set_expertise(username: str, body: ExpertiseInput, request: Request):
    body.actor = request.state.username
    return _call(pk.set_member_expertise, username, body.tags, actor=body.actor)


@router.get('/projects/{project_id}/activity')
def activity(project_id: str, request: Request, limit: int = 50, actor: str = "", action: str = ""):
    if request.state.member=="member":
        actor=request.state.username
    return _call(pk.list_activity, project_id, limit=limit, actor=actor, action=action)


@router.get('/projects/{project_id}/home')
def team_home(project_id: str):
    return _call(pk.team_home, project_id)


@router.get('/projects/{project_id}/handoff')
def handoff(project_id: str):
    return {"markdown": _call(pk.handoff_packet, project_id)}


@router.get('/projects/{project_id}/glossary')
def glossary(project_id: str):
    return _call(pk.glossary_list, project_id)


@router.post('/projects/{project_id}/glossary', status_code=201)
def glossary_add(project_id: str, body: GlossaryInput):
    return _call(pk.glossary_add, project_id, body.term, body.definition,
                 owner=body.owner, source_page_id=body.source_page_id, actor=body.actor)


@router.get('/projects/{project_id}/questions')
def questions(project_id: str, status: str = "open"):
    return _call(pk.list_questions, project_id, status=status)


@router.post('/projects/{project_id}/questions', status_code=201)
def question_add(project_id: str, body: QuestionInput):
    return _call(pk.question_add, project_id, body.question, context=body.context,
                 owner=body.owner, actor=body.actor)


@router.post('/questions/{question_id}/resolve')
def question_resolve(question_id: str, body: QuestionResolve):
    return _call(pk.resolve_question, question_id, page_id=body.page_id,
                 note=body.note, actor=body.actor)


@router.get('/projects/{project_id}/directory')
def directory(project_id: str):
    return _call(pk.directory, project_id)


@router.get('/templates')
def templates():
    return _call(pk.list_templates)


@router.post('/templates', status_code=201)
def create_template(body: TemplateInput):
    return _call(pk.create_template, body.name, kind=body.kind,
                 schema_docs=body.schema_docs, actor=body.actor)


@router.post('/templates/{template_id}/instantiate', status_code=201)
def instantiate(template_id: str, body: InstantiateInput, request: Request):
    user = request.state.username
    return _call(pk.create_project_from_template, template_id, body.name, user or body.owner,
                 protected=bool(user),
                 description=body.description, tier=body.tier, actor=body.actor)


@router.get('/projects/{project_id}/lineage')
def lineage(project_id: str):
    return _call(pk.project_lineage, project_id)


@router.post('/projects/{project_id}/sync-template')
def sync_template(project_id: str, actor: str = ""):
    return _call(pk.sync_template, project_id, actor=actor)


@router.get('/projects/{project_id}/overlays')
def overlays(project_id: str):
    return _call(pk.list_agent_overlays, project_id)


@router.post('/projects/{project_id}/overlays', status_code=201)
def set_overlay(project_id: str, body: OverlayInput):
    return _call(pk.set_agent_overlay, project_id, body.agent, role=body.role,
                 notes=body.notes, actor=body.actor)


@router.post('/projects/{project_id}/query')
def query(project_id: str, body: QueryInput, request: Request):
    if request.state.member:
        body.actor = body.viewer = request.state.username
        body.role = ""
    result = _call(pk.query, project_id, body.query, task_id=body.task_id,
                 k=body.k,
                 include_cross_cutting=body.include_cross_cutting,
                 trigger=body.trigger, session_id=body.session_id,
                 actor=body.actor, via_agent=body.via_agent, record=body.record,
                 chain_id=body.chain_id, hop=body.hop,
                 parent_receipt_id=body.parent_receipt_id,
                 reasoning_note=body.reasoning_note, action=body.action,
                 viewer=body.viewer, role=body.role)
    if body.shared_mode != "off":
        result["shared_results"] = []
        if body.shared_mode == "include" or not result.get("sufficient"):
            hits = sharing.search(project_id, request.state.username, body.query, body.k)
            result["shared_results"] = sharing.record_hits(
                project_id, request.state.username, result.get("receipt_id"), hits)
    return result


@router.get('/projects/{project_id}/receipts')
def list_receipts(project_id: str, task_id: str = "", limit: int = 100):
    return _call(pk.list_receipts, project_id, task_id=task_id, limit=limit)


@router.get('/projects/{project_id}/gaps')
def list_gaps(project_id: str, status: str = "open"):
    return _call(pk.list_memory_gaps, project_id, status=status)


@router.post('/gaps/{gap_id}/close')
def close_gap(gap_id: str, body: GapCloseInput):
    return _call(pk.close_memory_gap, gap_id, status=body.status,
                 closed_by=body.closed_by, note=body.note)


@router.get('/projects/{project_id}/feedback')
def project_feedback(project_id: str, task_id: str = "", feedback_id: str = "", limit: int = 100):
    return _call(pk.list_feedback, project_id, task_id=task_id, feedback_id=feedback_id, limit=limit)


@router.post('/projects/{project_id}/feedback/{feedback_id}/raw')
def confirm_feedback(project_id: str, feedback_id: str, body: ConfirmFeedback):
    return _call(pk.confirm_feedback_raw, project_id, feedback_id, task_id=body.task_id,
                 confirmed=body.confirmed, confirmed_by=body.confirmed_by, via_agent=body.via_agent)


@router.post('/tasks/{task_id}/feedback')
def record_feedback(task_id: str, body: FeedbackInput):
    task = _call(pk.get_task, task_id)
    return _call(pk.record_feedback, body.project_id or task["project_id"], task_id=task_id,
                 outcome=body.outcome, diagnosis=body.diagnosis,
                 receipt_ids=body.receipt_ids, page_ids=body.page_ids,
                 source=body.source)


@router.post('/receipts/{receipt_id}/used')
def mark_used(receipt_id: str, body: UsedPagesInput):
    return _call(pk.mark_pages_used, receipt_id, body.page_ids, project_id=body.project_id)


@router.get('/projects/{project_id}/memory-stats')
def memory_stats(project_id: str):
    return _call(pk.memory_stats, project_id)


@router.get('/projects/{project_id}/page-usage')
def page_usage(project_id: str):
    return _call(pk.page_usage, project_id)


@router.post('/projects/{project_id}/retrieval/chains', status_code=201)
def start_chain(project_id: str, body: ChainStart):
    return _call(pk.start_chain, project_id, question=body.question, task_id=body.task_id,
                 session_id=body.session_id, budget=body.budget)


@router.post('/retrieval/chains/{chain_id}/finish')
def finish_chain(chain_id: str, body: ChainFinish):
    return _call(pk.finish_chain, chain_id, decision=body.decision, note=body.note)


@router.get('/projects/{project_id}/retrieval/chains')
def list_chains(project_id: str, limit: int = 20):
    return _call(pk.list_chains, project_id, limit=limit)


@router.get('/retrieval/chains/{chain_id}/steps')
def chain_steps(chain_id: str):
    return _call(pk.chain_steps, chain_id)


@router.post('/projects/{project_id}/memory/read')
def read_pages(project_id: str, body: ReadInput):
    return _call(pk.read_pages, project_id, body.page_ids, chain_id=body.chain_id,
                 hop=body.hop, note=body.note, task_id=body.task_id,
                 actor=body.actor, via_agent=body.via_agent)


@router.post('/projects/{project_id}/memory/follow')
def follow_links(project_id: str, body: FollowInput):
    return _call(pk.follow_links, project_id, body.page_id, edge_types=body.edge_types or None,
                 direction=body.direction, chain_id=body.chain_id, hop=body.hop,
                 note=body.note, task_id=body.task_id,
                 actor=body.actor, via_agent=body.via_agent)


@router.get('/projects/{project_id}/pages/{page_id}/neighbors')
def page_neighbors(project_id: str, page_id: str, direction: str = "both"):
    return _call(pk.page_neighbors, project_id, page_id, direction=direction)


@router.get('/projects/{project_id}/error-book')
def error_book(project_id: str, status: str = "open"):
    return _call(pk.error_book_list, project_id, status=status)


@router.get('/projects/{project_id}/error-book/constraints')
def error_book_constraints(project_id: str):
    return _call(pk.error_book_constraints, project_id)


@router.post('/projects/{project_id}/error-book/scan')
def error_book_scan(project_id: str):
    return _call(pk.error_book_scan, project_id)


@router.post('/projects/{project_id}/error-book/autofix')
def error_book_autofix(project_id: str):
    return _call(pk.error_book_autofix, project_id)


@router.post('/projects/{project_id}/digest')
def digest(project_id: str, body: DigestInput):
    return _call(pk.digest, project_id, task_id=body.task_id, raw_ids=body.raw_ids,
                 proposal=body.proposal, dry_run=body.dry_run, mode=body.mode)


@router.post('/projects/{project_id}/lint')
def lint(project_id: str):
    return _call(pk.lint, project_id)


@router.post('/projects/{project_id}/candidates', status_code=201)
def create_candidate(project_id: str, body: CandidateInput, request: Request):
    if body.skill_body or body.validation_cases:
        body.proposed_by = sharing.require(request,"member","owner","reviewer")
    return _call(pk.create_candidate, project_id, **body.model_dump())


@router.get('/projects/{project_id}/candidates')
def list_candidates(project_id: str):
    return _call(pk.list_candidates, project_id)


@router.get('/candidates/{candidate_id}')
def get_candidate(candidate_id: str):
    return _call(pk.get_candidate, candidate_id)


@router.post('/candidates/{candidate_id}/review')
def review_candidate(candidate_id: str, body: CandidateReview, request: Request):
    body.reviewer = sharing.require(request,"owner","reviewer")
    return _call(pk.review_candidate, candidate_id, body.action, body.reviewer, body.comment,
                 body.validation_task_id)


@router.post('/candidates/{candidate_id}/promotion-payload')
def promotion_payload(candidate_id: str, submitted_by: str = ""):
    return _call(pk.candidate_promotion_payload, candidate_id, submitted_by)


@router.post('/projects/{project_id}/skills/propose', status_code=201)
def propose_skill(project_id: str, body: SkillProposeInput, request: Request):
    import wiki_skill_loop
    user = sharing.require(request, "member", "owner", "reviewer")
    return _call(wiki_skill_loop.propose, project_id, body.task_id, user,
                 consent=body.consent,
                 validation_cases=body.validation_cases or None)


@router.get('/projects/{project_id}/skills')
def skill_status(project_id: str):
    import wiki_skill_loop
    return _call(wiki_skill_loop.skill_status, project_id)


@router.get('/projects/{project_id}/tasks/{task_id}/skills')
def task_skills(project_id: str, task_id: str):
    import wiki_skill
    return {"active": _call(wiki_skill.active_skills, project_id, task_id)}


@router.get('/projects/{project_id}/skills/impact')
def skill_impact(project_id: str):
    import wiki_skill
    return {"text": _call(wiki_skill.impact_text, project_id)}


@router.post('/projects/{project_id}/skills/{candidate_id}/validate')
def validate_skill(project_id: str, candidate_id: str, body: SkillValidateInput, request: Request):
    import wiki_skill_loop
    if not body.confirmed:
        sharing.require(request, "member", "owner", "reviewer")
        return {"needs_confirmation": True,
                "preview": _call(wiki_skill_loop.preview_validation, project_id, candidate_id)}
    user = sharing.require(request, "owner", "reviewer")
    import skill_review
    if not body.options and skill_review.settings(project_id) != skill_review.DEFAULT:
        raise HTTPException(409,"请核对并明确提交本轮评估程序后再执行")
    return _call(wiki_skill_loop.validate, project_id, candidate_id, actor=user,
                 options=body.options.model_dump() if body.options else None)


@router.put('/projects/{project_id}/skill-review-settings')
def review_settings(project_id: str, body: ReviewOptions, request: Request):
    import skill_review
    sharing.require(request, "owner", "reviewer")
    return _call(skill_review.save, project_id, body.model_dump())


class SkillStep(BaseModel):
    action: Literal["search","fetch","apply","skip"]
    task_id: str
    query: str = Field(default="",max_length=240)
    skill_id: str = ""
    reason: str = Field(default="",max_length=240)
    receipt: str = ""


@router.post("/projects/{project_id}/skill-step")
def skill_step(project_id: str, body: SkillStep, request: Request):
    import skill_cycle
    actor = sharing.require(request,"owner","reviewer","member")
    return _call(skill_cycle.step,project_id,body.task_id,actor,request.state.member,
                 body.action,body.query,body.skill_id,body.reason,body.receipt)


class UsedReference(BaseModel):
    version_id: str = Field(pattern=r"^version_[0-9a-f]+$")
    kind: Literal["raw","project_wiki"]


class CycleInput(BaseModel):
    agent_session_id: str = Field(default="",pattern=r"^(?:dsh:[0-9a-f]{24}:[0-9a-f]{24})?$")
    used_references: list[UsedReference] = Field(default_factory=list, max_length=50)
    action: Literal["start","finish","inspect","discover","maintenance","prune","import",
                    "reserve","extend","checkpoint","draft"]
    task_id: str = ""
    title: str = Field(default="",max_length=180)
    text: str = Field(default="",max_length=20000)
    reason: str = Field(default="",max_length=1200)
    mode: Literal["auto","skills","wiki"] = "auto"
    outcome: Literal["success","failure","partial"] = "partial"
    page_ids: list[str] = Field(default_factory=list,max_length=16)
    parents: list[str] = Field(default_factory=list,max_length=2)
    cases: list[str] = Field(default_factory=list,max_length=100)
    event_id: str = ""
    confirmation: str = ""


@router.get("/projects/{project_id}/tasks/{task_id}/capture")
def capture_scope(project_id: str, task_id: str, request: Request):
    import skill_cycle
    import wiki_skill
    actor = sharing.require(request,"owner","reviewer","member")
    task = _call(skill_cycle.task_for,project_id,task_id,actor,request.state.member)
    if task["status"]!="open" or task["knowledge_mode"] not in ("auto","skills"):
        raise HTTPException(409,"仅开放中的技能工作任务可以启动桌面采集")
    return {"versions":[dict(candidate_id=s["candidate_id"],digest=s["digest"])
                        for s in _call(wiki_skill.active_skills,project_id,task_id)]}


class MaintenanceInput(BaseModel):
    role: Literal["wiki","skill"]
    session: str = Field(pattern=r"^[0-9a-f-]{36}$")
    action: str
    data: dict


@router.post("/projects/{project_id}/improvements/{task_id}/maintenance")
def maintenance_step(project_id: str,task_id: str,body: MaintenanceInput,request: Request):
    import maintenance_agent
    actor=sharing.require(request,"owner","reviewer")
    return _call(maintenance_agent.step,project_id,task_id,actor,body.role,body.session,body.action,body.data)


class AdvanceInput(BaseModel):
    step: Literal["wiki","skill","refresh"]
    consent: bool = False
    cases: list[str] = Field(default_factory=list,max_length=100)


@router.post("/projects/{project_id}/improvements/{task_id}/advance")
def advance_improvement(project_id: str, task_id: str, body: AdvanceInput, request: Request):
    import evolution
    user = sharing.require(request,"owner","reviewer")
    return _call(evolution.advance,project_id,task_id,user,body.step,body.consent,body.cases)


@router.get("/projects/{project_id}/improvements")
def improvements(project_id: str, request: Request):
    import evolution
    sharing.require(request, "owner", "reviewer")
    return _call(evolution.queue, project_id)


class LearningConsent(BaseModel):
    profile: str = "default"
    suite: str = ""
    check_files: list[str] = Field(default_factory=list,max_length=30)
    capture_tests: bool = Field(False,strict=True)
    auto_wiki: bool = Field(False,strict=True)
    auto_submit: bool = Field(False,strict=True)
    method_title: str = Field("",max_length=100)
    auto_upgrade: bool = Field(False,strict=True)
    skill_learning: bool = Field(False,strict=True)
    enabled: bool = Field(strict=True)
    cases: list[str] = Field(default_factory=list, max_length=100)


@router.get("/projects/{project_id}/learning")
def learning_status(project_id: str, request: Request):
    import learning
    sharing.require(request,"owner","reviewer","member")
    info=_call(learning.status,project_id)
    if request.state.member=="member":
        return dict(enabled=info["enabled"],check=info["check"])
    return info


@router.post("/projects/{project_id}/learning")
def learning_config(project_id: str, body: LearningConsent, request: Request):
    import learning
    actor = sharing.require(request,"owner")
    return _call(learning.configure,project_id,actor,body.enabled,body.cases,**body.model_dump(exclude={"enabled","cases"}))


@router.post("/projects/{project_id}/learning/{task_id}/retry")
def learning_retry(project_id: str, task_id: str, request: Request):
    import learning
    sharing.require(request,"owner")
    return _call(learning.retry,project_id,task_id)


class WorkspaceActivity(BaseModel):
    session: str = Field(pattern=r"^dsh:[0-9a-f]{24}:[0-9a-f]{24}$")
    state: Literal["working","paused"]


@router.post("/projects/{project_id}/tasks/{task_id}/activity")
def workspace_activity(project_id: str, task_id: str, body: WorkspaceActivity, request: Request):
    import learning
    actor = sharing.require(request,"owner","reviewer","member")
    return _call(learning.activity,project_id,task_id,actor,body.session,body.state)


@router.post("/projects/{project_id}/skill-cycle")
def skill_cycle_api(project_id: str, body: CycleInput, request: Request):
    import skill_cycle as cycle
    pid,tid,action = project_id,body.task_id,body.action
    actor=sharing.require(request,"owner","reviewer","member")
    role=request.state.member
    if action=="start":
        import skill_market
        _call(skill_market.follow_method,pid)
        task = _call(pk.create_task,pid,body.title,body.text,actor,body.agent_session_id,knowledge_mode=body.mode)
        import learning
        if learning.enrolled(pid,task["id"]):
            task["background_learning"] = True
        return task
    if action=="finish":
        _call(cycle.task_for,pid,tid,actor,role)
        import learning
        def capture_delivery():
            if body.agent_session_id:
                learning.check_session(tid,body.agent_session_id)
            learning.capture(pid,tid,actor,body.reason,body.text,body.used_references)
        result=_call(pk.complete_task,tid,body.outcome,body.reason,before_finish=capture_delivery)
        result["background_learning"]=learning.enrolled(pid,tid)
        result["execution"]=_call(cycle.diagnose,pid,tid)
        if role in ("owner","reviewer"):
            import evolution
            result["improvement"] = _call(evolution.item, pid, tid)
        result["discovery"]=[item for item in _call(cycle.findings,pid)
                             if any(row["task_id"]==tid for row in item["examples"])]
        return result
    if action=="inspect":
        _call(cycle.task_for,pid,tid,actor,role)
        return _call(cycle.diagnose,pid,tid)
    if action=="discover":
        return _call(cycle.findings,pid)
    if action=="maintenance":
        return _call(cycle.maintenance,pid)
    if action=="prune":
        sharing.require(request,"owner","reviewer")
        return _call(cycle.prune,pid,actor,body.confirmation)
    if action=="import":
        return _call(cycle.import_policy,pid,actor,body.event_id,body.cases)
    if action=="reserve":
        return _call(cycle.reserves,pid)
    if action=="extend":
        return _call(cycle.extend,pid,actor,body.parents,body.text,body.cases,body.reason)
    if action=="checkpoint":
        return _call(cycle.checkpoint,pid,tid,actor,role,body.text,body.confirmation)
    if action=="draft":
        return _call(cycle.draft,pid,tid,actor,role,body.title,body.text,body.page_ids,body.cases,body.reason)
