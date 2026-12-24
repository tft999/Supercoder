"""Single-organization project membership and reviewed public snapshots."""
import hashlib
import json
import re
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel, ConfigDict, Field

import db
import project_knowledge as pk

router = APIRouter(prefix="/projects/{project_id}")
OBJECTS = {"task_id": "project_tasks", "question_id": "team_questions",
           "receipt_id": "retrieval_receipts", "chain_id": "retrieval_chains",
           "candidate_id": "knowledge_candidates", "gap_id": "memory_gaps",
           "page_id": "wiki_pages", "feedback_id": "memory_feedback"}


def identity(request):
    auth = request.headers.get("authorization", "")
    if not auth:
        return ""
    account = db.resolve_api_token(auth[7:]) if auth.lower().startswith("bearer ") else None
    if not account:
        raise HTTPException(401, "请重新登录")
    return account["username"]


def membership(c, pid, user):
    rows = c.execute("SELECT username,role FROM share_members WHERE project_id=?", (pid,)).fetchall()
    if not rows:
        return ""  # historical local projects only
    if not user:
        raise HTTPException(401, "该项目需要登录")
    role = dict(rows).get(user)
    if not role:
        raise HTTPException(403, "无项目权限")
    return role


async def object_refs(request: Request):
    if request.method not in {"POST", "PUT", "PATCH"}:
        return {}
    raw = await request.body()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(422, "请提交 JSON")
    return payload if isinstance(payload,dict) else {}


def guard(request: Request, refs: dict = Depends(object_refs)):
    user = request.state.username = identity(request)
    request.state.member = ""
    pid = request.path_params.get("project_id")
    with closing(pk._connect()) as c:
        for key, table in OBJECTS.items():
            if key not in request.path_params:
                continue
            row = c.execute(f"SELECT project_id FROM {table} WHERE id=?",
                            (request.path_params[key],)).fetchone()
            if row:
                if pid and pid != row[0]:
                    raise HTTPException(404, "对象不属于当前项目")
                pid = row[0]
        if pid:
            if refs.get("project_id") and refs["project_id"] != pid:
                raise HTTPException(400 if "task_id" in request.path_params else 404, "项目不匹配")
            for key, table in {**OBJECTS, "raw_id":"raw_sources",
                               "source_page_id":"wiki_pages","parent_receipt_id":"retrieval_receipts"}.items():
                values = refs.get(key+"s", [])
                values = values if isinstance(values,list) else []
                for value in [refs.get(key), *values]:
                    if not value or not isinstance(value,str):
                        continue
                    row = c.execute(f"SELECT project_id FROM {table} WHERE id=?", (value,)).fetchone()
                    if row and row[0] != pid:
                        raise HTTPException(404, "引用不属于当前项目")
            request.state.member = membership(c, pid, user)
            if request.state.member == "member":
                for tid in (request.path_params.get("task_id"), refs.get("task_id")):
                    if isinstance(tid,str) and tid and c.execute("SELECT 1 FROM project_tasks WHERE id=? AND owner<>?",(tid,user)).fetchone():
                        raise HTTPException(403,"仅限本人工作记录")
            if request.state.member and request.query_params.get("viewer") not in ("", None, user):
                raise HTTPException(403, "身份不匹配")


def visible_projects(user):
    with closing(pk._connect()) as c:
        return [dict(r) for r in c.execute("""
            SELECT p.*,(SELECT role FROM share_members WHERE project_id=p.id AND username=?) AS my_role FROM projects p WHERE NOT EXISTS
              (SELECT 1 FROM share_members WHERE project_id=p.id)
            OR EXISTS (SELECT 1 FROM share_members WHERE project_id=p.id AND username=?)
            ORDER BY created_at DESC""", (user,user))]


def require(request, *roles):
    if not request.state.username:
        raise HTTPException(401, "请先登录")
    if request.state.member not in roles:
        raise HTTPException(403, "请先由项目负责人启用成员管理并授权")
    return request.state.username


class Grant(BaseModel):
    username: str
    role: Literal["member", "reviewer", "remove"]


@router.get("/sharing")
def status(project_id: str, request: Request):
    who, role = request.state.username, request.state.member
    with closing(pk._connect()) as c:
        project = c.execute("SELECT owner FROM projects WHERE id=?", (project_id,)).fetchone()
        if not project:
            raise HTTPException(404)
        members = [dict(r) for r in c.execute(
            "SELECT username,role FROM share_members WHERE project_id=?", (project_id,))]
        return dict(role=role, can_enable=bool(who and not role and who == project[0]),
                    members=members if role == "owner" else [])


@router.put("/sharing/members")
def grant(project_id: str, body: Grant, request: Request):
    user = request.state.username
    if not user:
        raise HTTPException(401)
    if not db.get_user_role(body.username):
        raise HTTPException(422, "平台账号不存在")
    with pk._repo_lock, closing(pk._connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        owner = c.execute("SELECT owner FROM projects WHERE id=?", (project_id,)).fetchone()
        if not owner or owner[0] != user:
            raise HTTPException(403, "仅项目负责人可以管理成员")
        c.execute("INSERT OR IGNORE INTO share_members VALUES (?,?,'owner')", (project_id,user))
        if body.username == user:
            if body.role != "member":
                raise HTTPException(409, "负责人不可移除或改为审核人")
        elif body.role == "remove":
            c.execute("DELETE FROM share_members WHERE project_id=? AND username=?", (project_id,body.username))
        else:
            c.execute("INSERT OR REPLACE INTO share_members VALUES (?,?,?)",
                      (project_id,body.username,body.role))
    return {"ok": True}


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    condition: str = Field(min_length=2, max_length=160)
    instruction: str = Field(min_length=2, max_length=500)
    check: str = Field(min_length=2, max_length=300)


class Proposal(BaseModel):
    skill_candidate_id: str = ""
    page_id: str
    base_revision: int
    alias: str = Field(min_length=2, max_length=100)
    method: str = Field(min_length=2, max_length=3000)
    limits: str = Field(min_length=2, max_length=800)
    scenarios: list[Scenario] = Field(default_factory=list, max_length=8)


class Decision(BaseModel):
    action: Literal["approve", "reject", "withdraw"]
    digest: str
    reason: str = Field(min_length=1, max_length=500)


def snapshot(c, pid, page_id):
    page = c.execute("SELECT * FROM wiki_pages WHERE project_id=? AND id=?", (pid,page_id)).fetchone()
    if not page or page["access"] not in ("project", "team"):
        raise HTTPException(404, "请选择本项目的团队页")
    digest = hashlib.sha256((pk._content_root()/page["path"]).read_bytes()).hexdigest()
    return page["revision"], digest


@router.post("/shares", status_code=201)
def submit(project_id: str, body: Proposal, request: Request):
    who = require(request, "owner", "member", "reviewer")
    public = {k: getattr(body,k).strip() for k in ("alias","method","limits")}
    if body.skill_candidate_id:
        import skill_cycle
        try:
            text=skill_cycle.export_policy(project_id,body.skill_candidate_id,body.page_id)
        except pk.KnowledgeError as exc:
            raise HTTPException(409,str(exc)) from exc
        if text!=public["method"] or body.scenarios:
            raise HTTPException(422,"共享技能须完整核对正文，不可混入其他场景")
        public["skill_digest"]=pk._digest(text)
    if body.scenarios:
        from task_trace import redact
        if len({s.condition.casefold() for s in body.scenarios}) != len(body.scenarios):
            raise HTTPException(422, "场景条件重复，请区分各自的适用范围")
        public["scenarios"] = [s.model_dump() for s in body.scenarios]
        for scenario in public["scenarios"]:
            for value in scenario.values():
                if redact(value) != value or re.search(
                        r"(?:proj|kp|raw|task|page|reuse|rr|exp)_[a-z0-9]+|[\r\n]|(?:密钥|密码|令牌)\s*[：:=]", value, re.I):
                    raise HTTPException(422, "请删除场景中的内部编号、凭据或换行")
    content = json.dumps(public, ensure_ascii=False, sort_keys=True)
    if any(not v for v in public.values()) or re.search(
            r"(?:proj|raw|page)_[a-f0-9]{8,}|https?://|[a-z]:[\\/]|[\w.-]+@[\w.-]+\.", content, re.I):
        raise HTTPException(422, "公开内容不能为空，请去掉内部标识、链接、路径和邮箱")
    with closing(pk._connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        revision, source = snapshot(c, project_id, body.page_id)
        if revision != body.base_revision:
            raise HTTPException(409, "原文版本已变化")
        prev = c.execute("SELECT * FROM shared_versions WHERE page_id=? ORDER BY version DESC LIMIT 1",
                         (body.page_id,)).fetchone()
        asset, version = (prev["asset_id"], prev["version"]+1) if prev else (pk._new_id("exp"),1)
        digest = hashlib.sha256((source+content).encode()).hexdigest()
        if prev and prev["state"] == "pending":
            if prev["digest"] == digest and prev["applicant"] == who:
                return dict(prev)
            raise HTTPException(409, "已有待审版本，请先退回或批准")
        c.execute("""INSERT INTO shared_versions
          (asset_id,version,project_id,page_id,revision,source_hash,public_json,digest,applicant,state,created)
          VALUES (?,?,?,?,?,?,?,?,?,'pending',?)""",
          (asset,version,project_id,body.page_id,revision,source,content,digest,who,pk._now()))
        return dict(c.execute("SELECT * FROM shared_versions WHERE asset_id=? AND version=?",
                              (asset,version)).fetchone())


@router.get("/shares")
def history(project_id: str, request: Request):
    require(request, "owner","member","reviewer")
    with closing(pk._connect()) as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM shared_versions WHERE project_id=? ORDER BY rowid DESC",(project_id,))]


@router.post("/shares/{asset}/{version}/decision")
def decide(project_id: str, asset: str, version: int, body: Decision, request: Request):
    who = require(request, "reviewer", "owner")
    with pk._repo_lock, closing(pk._connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT * FROM shared_versions WHERE project_id=? AND asset_id=? AND version=?",
                        (project_id,asset,version)).fetchone()
        if not row:
            raise HTTPException(404)
        if who == row["applicant"] and body.action != "withdraw":
            raise HTTPException(403, "提交人不能自审")
        allowed = ("published","superseded") if body.action == "withdraw" else ("pending",)
        if row["state"] not in allowed or body.digest != row["digest"] or not body.reason.strip():
            raise HTTPException(409, "请刷新审核预览并填写理由")
        state = {"approve":"published","withdraw":"withdrawn","reject":"rejected"}[body.action]
        if body.action == "approve":
            if not c.execute("SELECT 1 FROM share_members WHERE project_id=? AND username=?",
                             (project_id,row["applicant"])).fetchone():
                raise HTTPException(409, "申请人已离开项目")
            if snapshot(c,project_id,row["page_id"]) != (row["revision"],row["source_hash"]):
                raise HTTPException(409, "原文已变化，请退回重新申请")
            policy=json.loads(row["public_json"]).get("skill_digest")
            if policy and not c.execute("""SELECT 1 FROM wiki_skill_trials t
                  JOIN knowledge_candidates k ON k.id=t.candidate_id
                  WHERE k.project_id=? AND t.active=1 AND json_extract(t.snapshot,'$.digest')=?
                  AND json_array_length(k.page_ids_json)=1 AND json_extract(k.page_ids_json,'$[0]')=?""",
                  (project_id,policy,row["page_id"])).fetchone():
                raise HTTPException(409,"来源技能已替换，请重提")
            c.execute("UPDATE shared_versions SET state='superseded' WHERE asset_id=? AND state='published'",
                      (asset,))
        c.execute("UPDATE shared_versions SET state=? WHERE asset_id=? AND version=?", (state,asset,version))
        c.execute("INSERT INTO share_decisions VALUES (?,?,?,?,?,?)",
                  (asset,version,who,body.action,body.reason,pk._now()))
        return dict(asset_id=asset,version=version,state=state)


def search(pid, user, query, k):
    terms = pk._tokens(query)
    hits = []
    with closing(pk._connect()) as c:
        if not membership(c,pid,user):
            return []
        for row in c.execute("""SELECT asset_id,version,public_json FROM shared_versions
                               WHERE project_id<>? AND state='published'""", (pid,)):
            data = json.loads(row["public_json"])
            common = terms & pk._tokens(" ".join(data[k] for k in ("alias","method","limits")))
            # Overlapping vocabulary suggests a topic, never permission to apply a rule.
            context = max((len(terms & pk._tokens(s["condition"]))
                           for s in data.get("scenarios", [])), default=0)
            if common or context:
                score = len(common) + len(common & pk._tokens(data["alias"])) + min(context, 3)
                hits.append(dict(asset_id=row["asset_id"],version=row["version"],score=score,**data))
    return sorted(hits,key=lambda h:(-h["score"],h["asset_id"]))[:max(1,min(20,k))]


def record_hits(pid, who, receipt_id, hits):
    if not hits:
        return []
    visible = []
    with closing(pk._connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        if not membership(c, pid, who):
            return []
        for hit in hits:
            pair = hit["asset_id"], hit["version"]
            if not c.execute("""SELECT 1 FROM shared_versions WHERE asset_id=? AND version=?
                                AND state='published' AND project_id<>?""", (*pair,pid)).fetchone():
                continue
            if receipt_id:
                event = pk._new_id("reuse")
                c.execute("""INSERT INTO reuse_events
                    (id,project_id,receipt_id,asset_id,version,actor,created_at)
                    VALUES (?,?,?,?,?,?,?)""", (event,pid,receipt_id,*pair,who,pk._now()))
                hit["event_id"] = event
            visible.append(hit)
    return visible


class Use(BaseModel):
    action: Literal["cite","derive","skip"]
    note: str = Field(default="", max_length=1200)
    confirmation: str = ""
    scenario: int = Field(default=0, ge=0, le=8, strict=True)


class Outcome(BaseModel):
    result: Literal["success","failure"]
    test_ref: str = Field(min_length=1,max_length=600)
    observed: str = Field(default="", max_length=600)


EVENT_SQL = """SELECT e.*,s.state,s.public_json,o.result,o.test_ref,
    COALESCE(ch.scenario,0) AS scenario,ch.observed FROM reuse_events e
    LEFT JOIN reuse_choices ch ON ch.event_id=e.id
    JOIN shared_versions s ON e.asset_id=s.asset_id AND e.version=s.version
    LEFT JOIN reuse_outcomes o ON o.event_id=e.id WHERE e.project_id=? AND e.actor=?"""


def event_for(c, pid, who, eid):
    membership(c,pid,who)
    row = c.execute(EVENT_SQL+" AND e.id=?", (pid,who,eid)).fetchone()
    if not row:
        raise HTTPException(404, "无对应检索记录")
    return row


def view_event(row):
    data = dict(row)
    public = json.loads(data.pop("public_json"))
    if data["state"] != "withdrawn":
        data.update(public)
    return data


@router.get("/reuse")
def events(project_id: str, request: Request, receipt_id: str = "", task_id: str = ""):
    who = require(request,"member","owner","reviewer")
    with closing(pk._connect()) as c:
        rows = c.execute(EVENT_SQL + """
            AND (?='' OR e.receipt_id=?)
            AND (?='' OR EXISTS (SELECT 1 FROM retrieval_receipts r
                WHERE r.id=e.receipt_id AND r.project_id=e.project_id AND r.task_id=?))
            ORDER BY e.rowid DESC LIMIT 100""",
            (project_id, who, receipt_id, receipt_id, task_id, task_id))
        return [view_event(row) for row in rows]


def derive(pid, who, row, body, selected):
    """Recover a partial retry by event ID, keeping source paths out of B."""
    public = json.loads(row["public_json"])
    key = row["id"]
    ref = f"{row['asset_id']} v{row['version']}"
    title = public["alias"][:50]+" · "+key
    local = (f"\n\n## 已选场景 {body.scenario}\n{selected['condition']}\n\n{selected['instruction']}"
             f"\n\n## 验收条件\n{selected['check']}") if selected else ""
    content = (f"## 共享方法\n{public['method']}\n\n## 适用范围\n{public['limits']}{local}"
               f"\n\n## 本项目调整\n{body.note.strip()}\n\n来源版本 {ref}")
    fingerprint = hashlib.sha256(json.dumps([pid,who,key,content],ensure_ascii=False).encode()).hexdigest()
    if not body.confirmation:
        return dict(preview=True,project_id=pid,title=title,body=content,confirmation=fingerprint)
    if body.confirmation != fingerprint:
        raise HTTPException(409,"预览已变化，请重新确认")
    old = next((p for p in pk.list_wiki_pages(pid) if p["topic_key"]==key),None)
    if old:
        if old["body"].strip()!=content.strip() or old["owner"]!=who:
            raise HTTPException(409,"本地草稿已变化")
        return old["id"]
    raw = next((r for r in pk.list_raw_sources(pid) if r["source_version"]==key),None)
    if not raw:
        raw = pk.add_raw_source(pid,"human_document",row["public_json"],actor=who,
                                source_version=key,summary=ref,via_agent="reuse")
    page = pk.create_wiki_page(pid,title=title,kind="procedure",body=content,
        source_refs=[raw["id"]],actor=who,owner=who,via_agent="reuse",topic_key=key,status="draft")
    return page["id"]


@router.post("/reuse/{event_id}")
def reuse(project_id: str, event_id: str, body: Use, request: Request):
    who = require(request,"member","owner","reviewer")
    if body.action != "cite" and not body.note.strip():
        raise HTTPException(422,"请填写本项目差异或不适用原因")
    with pk._repo_lock, closing(pk._connect()) as c, c:
        row = event_for(c,project_id,who,event_id)
        if row["action"] != "found":
            if (row["action"],row["note"],row["scenario"]) == (body.action,body.note,body.scenario):
                return view_event(row)
            raise HTTPException(409,"该命中已有决定，请重新检索")
        if row["state"] != "published":
            raise HTTPException(409,"共享版本已更新或撤回，请重新检索")
        options = json.loads(row["public_json"]).get("scenarios", [])
        if body.scenario and (body.action == "skip" or body.scenario > len(options)):
            raise HTTPException(422, "场景编号无效，跳过时请勿选择场景")
        if options and body.action != "skip" and (not body.scenario or not body.note.strip()):
            raise HTTPException(422, "请先核对目标项目，指定 scenario 编号并在 note 中给出本地依据。无法确定时请跳过")
        selected = options[body.scenario-1] if body.scenario else None
        page_id = None
        if body.action=="derive":
            page_id = derive(project_id,who,row,body,selected)
            if isinstance(page_id,dict):
                return page_id
        c.execute("BEGIN IMMEDIATE")
        current = event_for(c,project_id,who,event_id)
        if current["action"]!="found" or current["state"]!="published":
            raise HTTPException(409,"状态已变化，请刷新")
        if selected:
            c.execute("INSERT INTO reuse_choices(event_id,scenario) VALUES (?,?)",(event_id,body.scenario))
        c.execute("""UPDATE reuse_events SET action=?, note=?, derived_page_id=?, decided_at=?
                     WHERE id=?""",(body.action,body.note,page_id,pk._now(),event_id))
        return view_event(event_for(c,project_id,who,event_id))


@router.post("/reuse/{event_id}/outcome")
def report(project_id: str, event_id: str, body: Outcome, request: Request):
    who = require(request,"member","owner","reviewer")
    with closing(pk._connect()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row = event_for(c,project_id,who,event_id)
        if row["action"] not in ("cite","derive") or not body.test_ref.strip():
            raise HTTPException(409,"需要明确采用并提供验证依据")
        observed = body.observed.strip()
        if bool(row["scenario"]) != bool(observed):
            raise HTTPException(422, "有场景时须用 observed 记录验收条件的实际表现，无场景时请留空")
        if row["result"]:
            if (row["result"],row["test_ref"],row["observed"] or "") != (body.result,body.test_ref,observed):
                raise HTTPException(409,"已记录其他结果")
        else:
            if observed:
                c.execute("UPDATE reuse_choices SET observed=? WHERE event_id=?",(observed,event_id))
            c.execute("INSERT INTO reuse_outcomes VALUES (?,?,?,?,?)",
                      (event_id,body.result,body.test_ref,who,pk._now()))
        return view_event(event_for(c,project_id,who,event_id))


@router.get("/reuse-stats")
def stats(project_id: str, request: Request):
    require(request,"member","owner","reviewer")
    with closing(pk._connect()) as c:
        return [dict(r) for r in c.execute("""
            SELECT s.asset_id,s.version,s.state,count(e.id) AS hits,
                sum(CASE WHEN e.action IN ('cite','derive') THEN 1 ELSE 0 END) AS adopted,
                sum(CASE WHEN e.action='skip' THEN 1 ELSE 0 END) AS skipped,
                sum(CASE WHEN o.result='success' THEN 1 ELSE 0 END) AS successes,
                sum(CASE WHEN o.result='failure' THEN 1 ELSE 0 END) AS failures,
                sum(CASE WHEN t.report IS NOT NULL AND k.status='accepted' THEN 1 ELSE 0 END) AS local_accepted,
                sum(CASE WHEN t.report IS NOT NULL AND k.status='rejected' THEN 1 ELSE 0 END) AS local_rejected
            FROM shared_versions s LEFT JOIN reuse_events e
            ON s.asset_id=e.asset_id AND s.version=e.version
            LEFT JOIN reuse_outcomes o ON e.id=o.event_id
            LEFT JOIN skill_origins g ON g.kind='shared' AND g.parent=e.id
            LEFT JOIN wiki_skill_trials t ON t.candidate_id=g.candidate_id
            LEFT JOIN knowledge_candidates k ON k.id=g.candidate_id
            WHERE s.project_id=? GROUP BY s.asset_id,s.version ORDER BY s.rowid DESC""",(project_id,))]
