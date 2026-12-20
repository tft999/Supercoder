"""Explicit, version-bound feedback from a reuse event to the source team."""
from contextlib import closing
import hashlib
import json
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import project_knowledge as pk
import sharing
from task_trace import redact

router = APIRouter(prefix="/projects/{project_id}")
MEMBERS = ("owner", "reviewer", "member")


class Advice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    advice: str = Field(min_length=8, max_length=500)
    confirmation: str = ""


class Review(BaseModel):
    action: Literal["accept", "dismiss"]
    base_revision: int = Field(ge=0)


@router.post("/reuse/{event_id}/suggestion")
def suggest(project_id: str, event_id: str, body: Advice, request: Request):
    actor = sharing.require(request, *MEMBERS)
    text = body.advice
    if redact(text) != text or re.search(
            r"(?:proj|kp|raw|task|page|reuse|rr|exp)_[a-z0-9]+|[/\\]|https?:|@|\x60|\[\[|[\r\n]|"
            r"\b\d{1,3}(?:\.\d{1,3}){3}\b|(?:密钥|密码|令牌)\s*[：:=]", text, re.I):
        raise HTTPException(422, "请删除内部标识、地址、凭据、路径和代码，仅保留通用建议")
    with closing(pk._connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        event = sharing.event_for(c, project_id, actor, event_id)
        if event["state"] == "withdrawn" or not event["result"] or event["action"] not in ("cite","derive"):
            raise HTTPException(409, "仅能对已采用、已验证且未撤回的经验反馈")
        if any(v and v.strip() and v.strip() in text for v in (event["test_ref"],event["note"],event["observed"])):
            raise HTTPException(422, "请勿复制本地验证依据或内部备注")
        public = dict(asset_id=event["asset_id"], version=event["version"], advice=text)
        token = hashlib.sha256(json.dumps([actor, project_id, event_id, public]).encode()).hexdigest()
        if not body.confirmation:
            return dict(preview=True, public=public, confirmation=token)
        if token != body.confirmation:
            raise HTTPException(409, "建议已经变化，请重新预览")
        old = c.execute("SELECT advice,state FROM reuse_suggestions WHERE event_id=?", (event_id,)).fetchone()
        if old:
            if old["advice"] != text:
                raise HTTPException(409, "该次验证已经提交过建议")
            return dict(state=old["state"])
        c.execute("INSERT INTO reuse_suggestions(id,event_id,advice,created) VALUES(?,?,?,?)",
                  (pk._new_id("suggest"), event_id, text, pk._now()))
        return dict(state="pending")


INBOX = """SELECT f.id,f.advice,f.created,f.state,f.revision,e.asset_id,e.version,
    s.page_id,s.public_json,s.state AS version_state,p.revision AS current_revision
    FROM reuse_suggestions f JOIN reuse_events e ON e.id=f.event_id
    JOIN shared_versions s ON s.asset_id=e.asset_id AND s.version=e.version
    JOIN wiki_pages p ON p.id=s.page_id AND p.project_id=s.project_id
    WHERE s.project_id=? AND p.access IN ('team','project')"""


@router.get("/reuse-suggestions")
def suggestions(project_id: str, request: Request):
    who = sharing.require(request, *MEMBERS)
    with closing(pk._connect()) as c:
        incoming = [dict(r) for r in c.execute(INBOX+" ORDER BY f.rowid DESC", (project_id,))]
        sent = [dict(r) for r in c.execute("""
            SELECT f.event_id,f.advice,f.state FROM reuse_suggestions f
            JOIN reuse_events e ON e.id=f.event_id WHERE e.project_id=? AND e.actor=?""", (project_id,who))]
        available = [dict(asset_id=r["asset_id"], version=r["version"], **json.loads(r["public_json"]))
                     for r in c.execute("SELECT asset_id,version,public_json FROM shared_versions "
                                        "WHERE state='published' AND project_id<>? ORDER BY rowid DESC",(project_id,))]
        return dict(incoming=incoming, sent=sent, available=available)


@pk.atomic_write
def resolve(pid, sid, actor, body):
    c = pk._connect()
    if sharing.membership(c,pid,actor) not in ("owner","reviewer"):
        raise HTTPException(403, "仅负责人或审核人可以处理")
    row = c.execute(INBOX+" AND f.id=?", (pid,sid)).fetchone()
    if not row:
        raise HTTPException(404, "找不到建议")
    if row["state"] != "pending":
        raise HTTPException(409, "建议已处理")
    revision = raw_id = None
    state = "dismissed"
    if body.action == "accept":
        if row["version_state"] == "withdrawn" or row["current_revision"] != body.base_revision:
            raise HTTPException(409, "经验已撤回或 Wiki 已变化，请刷新")
        page = pk.get_wiki_page(row["page_id"], viewer=actor)
        if page["status"] not in ("draft","reviewed"):
            raise HTTPException(409, "原页已归档或被替代")
        ref = f"{row['asset_id']} v{row['version']}"
        raw = pk.add_raw_source(pid,"task_feedback",row["advice"],filename="suggestion.txt",
                                actor=actor,source_version=ref,summary="跨项目改进建议 · "+ref)
        raw_id = raw["id"]
        updated = pk.update_wiki_page(page["id"], actor=actor, base_revision=body.base_revision,
                    body=page["body"].rstrip()+f"\n\n## 复用反馈 · 共享 v{row['version']}\n\n"+row["advice"],
                    source_refs=[*page["source_refs"],raw_id],status="draft")
        state, revision = "accepted", updated["revision"]
    c.execute("""UPDATE reuse_suggestions SET state=?,decided_by=?,decided_at=?,revision=?,raw_id=?
                 WHERE id=?""", (state,actor,pk._now(),revision,raw_id,sid))
    return dict(state=state, revision=revision)


@router.post("/reuse-suggestions/{suggestion_id}")
def review(project_id: str, suggestion_id: str, body: Review, request: Request):
    actor = sharing.require(request,"owner","reviewer")
    try:
        return resolve(project_id,suggestion_id,actor,body)
    except pk.KnowledgeError as exc:
        raise HTTPException(409,"写入未完成，请刷新后核对当前版本") from exc
