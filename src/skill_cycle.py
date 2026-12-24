"""Task routing, reviewable knowledge maintenance and local skill adaptation."""
from contextlib import closing
from collections import defaultdict
import json
import re

import project_knowledge as pk
import wiki_skill
import task_trace


def select(con, pid, query, mode, *, semantic_goal=None):
    """Match only descriptions. Never use past answers as task search terms."""
    if con is not None and mode=="auto":
        import skill_retrieval
        pool = [s for s in wiki_skill.available(con,pid) if not s["stale"]]
        return skill_retrieval.rank(pool,query,semantic_goal)
    words = pk._tokens(query) - {"任务","项目","测试","处理","需要","验证","修复","the","and","for"}
    words = {w for w in words if len(w)>1 and not w.isnumeric()}
    ranked = []
    for s in wiki_skill.available(con, pid):
        strong = words & pk._tokens(s["title"]+" "+s["scope"])
        hits = words & pk._tokens(s["abstract"])
        score = 3*len(strong)+len(hits-strong)
        if mode=="auto" and (score<2 or not (strong or len(hits)>=2)):
            continue
        ranked.append(dict(id=s["candidate_id"], title=s["title"], score=score,
                           matched=sorted(strong|hits)[:10], digest=s["digest"]))
    ranked.sort(key=lambda r:(-r["score"],r["title"],r["id"]))
    return dict(mode=mode,selected=ranked[:3] if mode=="auto" else ranked)


def verify(con,pid,decision):
    pool = {s["candidate_id"]:s for s in wiki_skill.available(con,pid)
            if decision["mode"]!="auto" or not s["stale"]}
    for entry in decision["selected"]:
        if pool.get(entry["id"],{}).get("digest")!=entry["digest"]:
            raise pk.Conflict("技能版本已变更，请重新检索")
    return pool


def bind(con, tid, decision, epoch, event_count):
    for entry in decision["selected"]:
        con.execute("INSERT OR IGNORE INTO task_skill_pins VALUES(?,?)",(tid,entry["id"]))
    con.execute("INSERT INTO skill_boundaries VALUES(?,?,?,?,?)",
                (tid,epoch,event_count,json.dumps(decision,ensure_ascii=False),pk._now()))


def fingerprint(data):
    return pk._digest(json.dumps(data,sort_keys=True,ensure_ascii=False))


def findings(pid):
    """Group repeated observed failures. A failed test alone is not a causal diagnosis."""
    import wiki_skill_loop as loop
    with closing(pk._connect()) as con:
        data=con.execute("""SELECT t.id,c.packet FROM project_tasks t JOIN task_consolidations c
            ON c.task_id=t.id WHERE t.project_id=? AND t.task_kind='work' AND c.status!='excluded'
            ORDER BY t.completed_at DESC,t.id LIMIT 60""",(pid,)).fetchall()
    groups=defaultdict(dict)
    for tid,packet in data:
        trace=json.loads(packet)
        if any(e["run_id"] in ("baseline","candidate") for e in trace["events"]):
            continue
        used={f["candidate_id"] for f in trace.get("skill_feedback",[])}
        for e in trace["events"]:
            if e["kind"]!="test":
                continue
            try:
                _,text=loop._read_raw(pid,e["raw_id"])
            except pk.Conflict:
                continue
            content,_=loop._event_payload(text)
            case=content.partition("\n")[0].strip()[:120]
            if not case:
                continue
            cid = e.get("skill_id", e["run_id"])
            groups[case][tid]=dict(task_id=tid,raw_id=e["raw_id"],passed=e["exit_code"]==0,
                                   skill=cid if cid in used else None)
    result=[]
    for case,rows in groups.items():
        failures=[row for row in rows.values() if not row["passed"]]
        if len(failures)<2:
            continue
        kind="review" if any(row["skill"] for row in failures) else "discover"
        result.append(dict(case=case,kind=kind,failures=len(failures),passes=len(rows)-len(failures),
                           examples=failures[:3]+[r for r in rows.values() if r["passed"]][:1]))
    return sorted(result,key=lambda e:(-e["failures"],e["case"]))[:12]



def maintenance(pid):
    """Only consolidate unreferenced drafts. A shared topic is not proof of equivalence."""
    with closing(pk._connect()) as con:
        ids=[r[0] for r in con.execute("SELECT id FROM wiki_pages WHERE project_id=? AND status!='archived'",(pid,))]
        protected={r[0] for r in con.execute("SELECT page_id FROM shared_versions WHERE project_id=?",(pid,))}
        protected.update(r[0] for r in con.execute("SELECT derived_page_id FROM reuse_events WHERE project_id=?",(pid,)))
        for row in con.execute("SELECT page_ids_json FROM knowledge_candidates WHERE project_id=?",(pid,)):
            protected.update(json.loads(row[0]))
    pages=[pk.get_wiki_page(key) for key in ids]
    for p in pages:
        protected.update([p.get("up"),p.get("supersedes")])
        protected.update(p.get("derived_from") or [])
        for targets in p.get("edges",{}).values():
            protected.update(targets)
        protected.update(re.findall(r"\[\[([^]|#]+)",p["body"]))
    groups,topics=defaultdict(list),defaultdict(list)
    for p in pages:
        if (p["access"]!="team" or p["authority"]=="personal" or p["status"] not in ("draft","reviewed")
                or p["memory_scope"]!="long_term" or p["id"] in protected or p["title"] in protected):
            continue
        text=p["body"].strip()
        if not text:
            continue
        if p.get("topic_key"):
            topics[p["topic_key"]].append((p["id"],pk._digest(text)))
        if (p["status"]!="draft" or not p["source_refs"] or any(p.get("edges",{}).values())
                or p.get("derived_from") or p.get("supersedes") or "[[" in text):
            continue
        scope=[p.get(k) for k in ("topic_key","stage_key","kind","wiki_type","authority",
              "authority_ref","valid_until","confidence","up","owner")]
        groups[fingerprint([scope,text])].append(p)
    changes=[]
    for group in groups.values():
        if len(group)<2:
            continue
        group.sort(key=lambda p:(p["updated_at"],p["id"]))
        changes.append([dict(id=p["id"],title=p["title"],revision=p["revision"],
                       body_hash=pk._digest(p["body"]),refs=p["source_refs"]) for p in group])
    conflicts=[dict(topic=k,pages=[x[0] for x in v]) for k,v in topics.items()
               if len({x[1] for x in v})>1]
    return dict(duplicates=changes,review=conflicts,confirmation=fingerprint([pid,changes]))


@pk.atomic_write
def prune(pid,actor,confirmation):
    plan=maintenance(pid)
    if not confirmation or plan["confirmation"]!=confirmation:
        raise pk.Conflict("治理计划已变化，请重新预览")
    archived=[]
    for group in plan["duplicates"]:
        pages=[pk.get_wiki_page(p["id"]) for p in group]
        keep=pages[0]
        refs=list(dict.fromkeys(ref for p in pages for ref in p["source_refs"]))
        aliases=list(dict.fromkeys([p["title"] for p in pages[1:]]+[a for p in pages for a in p["aliases"]]))
        tags=list(dict.fromkeys(a for p in pages for a in p["tags"]))
        pk.update_wiki_page(keep["id"],base_revision=keep["revision"],actor=actor,
            via_agent="wiki_consolidation",source_refs=refs,aliases=aliases,tags=tags)
        for p in pages[1:]:
            pk.update_wiki_page(p["id"],base_revision=p["revision"],actor=actor,
                                via_agent="wiki_consolidation",status="archived")
            archived.append(dict(page=p["id"],canonical=keep["id"]))
    return dict(archived=archived)


def export_policy(pid,cid,page_id):
    candidate=pk.get_candidate(cid)
    if not candidate.get("trial") or candidate["project_id"]!=pid or candidate["page_ids"]!=[page_id]:
        raise pk.Conflict("只允许导出本项目单一来源的技能")
    with closing(pk._connect()) as con:
        if con.execute("SELECT 1 FROM reuse_events WHERE derived_page_id=?",(page_id,)).fetchone():
            raise pk.Conflict("派生页不可二次发布为共享技能")
    text=pk.candidate_promotion_payload(cid)["content"]
    if (len(text)>3000 or text.strip()!=text or task_trace.redact(text)!=text or
            re.search(r"(?:kp|cand|task|raw|proj|reuse|rr|exp)_[a-z0-9]+|(?:密码|令牌|密钥)\s*[:：=]",text,re.I)):
        raise pk.KnowledgeError("请先移除内部编号、敏感信息及首尾空白，正文上限 3000 字")
    return text


def origin(cid,kind,parent,details):
    with closing(pk._connect()) as con:
        con.execute("INSERT INTO skill_origins VALUES(?,?,?,?)",
                    (cid,kind,parent,json.dumps(details,ensure_ascii=False)))


@pk.atomic_write
def import_policy(pid,actor,event_id,cases):
    import sharing
    with closing(pk._connect()) as con:
        row=sharing.event_for(con,pid,actor,event_id)
        if row["state"]!="published" or row["action"]!="derive" or not row["derived_page_id"]:
            raise pk.Conflict("请先确认采用已发布的共享版本并派生本地页")
        details=json.loads(row["public_json"])
        if details.get("skill_digest")!=pk._digest(details["method"]):
            raise pk.Conflict("该共享版本未包含已验证技能")
        if con.execute("SELECT 1 FROM skill_origins WHERE kind='shared' AND parent=?",(event_id,)).fetchone():
            raise pk.Conflict("此采用记录已有本地候选")
    if not cases:
        raise pk.KnowledgeError("目标项目必须提供本地独立用例")
    candidate=pk.create_candidate(pid,title=details["alias"],page_ids=[row["derived_page_id"]],
        target_resource_type="skill",abstract=details["limits"],scope=row["note"],
        proposed_by=actor,skill_body=details["method"],validation_cases=cases)
    origin(candidate["id"],"shared",event_id,dict(asset=row["asset_id"],version=row["version"]))
    return candidate



def reserves(pid):
    result=[]
    for c in pk.list_candidates(pid):
        t=c.get("trial")
        if c["status"] != "rejected" or not t or not (t["report"] or {}).get("neutral"):
            continue
        with closing(pk._connect()) as con:
            try:
                wiki_skill.check_sources(con,c,t)
            except pk.Conflict:
                continue
            live=wiki_skill.current(con,pid,c["title"])
            if (live["id"] if live else None)!=t["baseline_id"]:
                continue
            result.append(dict(id=c["id"],title=c["title"],body=t["body"],cases=t["cases"],
                               baseline=t["baseline_id"],score=t["report"]["after"]))
    return result


@pk.atomic_write
def extend(pid,actor,parents,body,cases,reason):
    if not 1<=len(parents)<=2 or len(set(parents))!=len(parents):
        raise pk.KnowledgeError("选择一至两个不同的中性候选")
    pool={item["id"]:item for item in reserves(pid)}
    if not all(key in pool for key in parents):
        raise pk.Conflict("候选已过期或不属于本项目可复验集合")
    base=pool[parents[0]]
    if any(pool[key]["title"]!=base["title"] for key in parents):
        raise pk.Conflict("只允许组合同名技能")
    if len(parents)==2 and (not body.strip() or body.strip() in [pool[k]["body"] for k in parents]):
        raise pk.KnowledgeError("合并提案须提供新的完整正文")
    if not reason.strip() or not cases or not any(x.strip() for x in cases):
        raise pk.KnowledgeError("请提供复验理由和新增独立用例")
    pages=list(dict.fromkeys(p for k in parents for p in pk.get_candidate(k)["page_ids"]))
    previous=list(dict.fromkeys(c for k in parents for c in pool[k]["cases"]))
    if any(c.strip() in previous for c in cases): # the combined suite always retains both parents
        raise pk.Conflict("只填写新增用例，原用例会自动保留")
    candidate=pk.create_candidate(pid,title=base["title"],page_ids=pages,target_resource_type="skill",
        proposed_by=actor,abstract=reason,skill_body=body.strip() or base["body"],
        validation_cases=previous+cases)
    origin(candidate["id"],"neutral",parents[0],dict(parents=parents,added=cases))
    return candidate


def task_for(pid,tid,actor,role):
    t=pk.get_task(tid)
    if t["project_id"]!=pid or t["task_kind"]!="work":
        raise pk.NotFound("请选择本项目工作任务")
    if t["owner"]!=actor and role not in ("owner","reviewer"):
        raise pk.Forbidden("需要任务负责人或项目审阅权限")
    return t


def diagnose(pid,tid):
    trace=task_trace.get(pid,tid)
    mapped={f["candidate_id"] for f in trace.get("skill_feedback",[])}
    counts=defaultdict(int)
    for e in trace["events"]:
        if e["kind"]=="error":
            counts["执行错误待核查"]+=1
        elif e["kind"]=="test":
            key="测试通过" if e["exit_code"]==0 else (
                  "关联技能的失败" if e.get("skill_id",e["run_id"]) in mapped else "未归属技能的失败")
            counts[key]+=1
    return dict(task_id=tid,status=trace["status"],counts=dict(counts),
                acceptance=trace.get("acceptance", {"status":"unverified"}),
                searches=trace.get("searches",[]),boundaries=trace.get("boundaries",[]),feedback=trace.get("skill_feedback",[]),
                advice="关联不等于归因。用同一输入对照基线、候选与环境，再决定是否修改规则。")


def checkpoint(pid,tid,actor,role,goal,confirmation):
    task=task_for(pid,tid,actor,role)
    if task["status"]!="open" or task["knowledge_mode"]=="wiki" or not goal.strip():
        raise pk.Conflict("需要开放的技能工作任务及下一段目标")
    with closing(pk._connect()) as con:
        decision=select(con,pid,goal,task["knowledge_mode"])
    return _checkpoint(pid,tid,actor,role,goal,confirmation,decision)


@pk.atomic_write
def _checkpoint(pid,tid,actor,role,goal,confirmation,decision):
    task=task_for(pid,tid,actor,role)
    if task["knowledge_mode"] not in ("auto","skills") or task["status"]=="done":
        raise pk.Conflict("仅正在执行的技能任务可建立检查点")
    if not goal.strip():
        raise pk.KnowledgeError("需要说明下一段目标")
    con=pk._connect()
    last=con.execute("SELECT * FROM skill_boundaries WHERE task_id=? ORDER BY epoch DESC LIMIT 1",(tid,)).fetchone()
    if not last:
        raise pk.Conflict("旧任务没有起始版本记录")
    count=con.execute("SELECT count(*) FROM task_events WHERE task_id=?",(tid,)).fetchone()[0]
    if count<=last["event_count"]:
        raise pk.Conflict("本段没有新增执行证据")
    verify(con,pid,decision)
    decision.update(goal=task_trace.redact(goal),actor=actor)
    plan=dict(task_id=tid,epoch=last["epoch"]+1,event_count=count,
              before=json.loads(last["decision"])["selected"],after=decision)
    signature=fingerprint(plan)
    if not confirmation:
        return dict(plan,confirmation=signature)
    if confirmation!=signature:
        raise pk.Conflict("证据或可用版本发生变化，请重新预览")
    bind(con,tid,decision,plan["epoch"],count)
    return dict(plan,applied=True)


@pk.atomic_write
def draft(pid,tid,actor,role,title,body,pages,cases,reason):
    task=task_for(pid,tid,actor,role)
    if task["status"]!="done" or not body.strip() or not cases or not reason.strip():
        raise pk.KnowledgeError("工作任务须完成，请填写正文、独立验证用例和提案理由")
    trace=task_trace.get(pid,tid)
    refs={r["id"] for r in trace["raw"]}
    if not any(refs.intersection(pk.get_wiki_page(p)["source_refs"]) for p in pages):
        raise pk.Conflict("来源页尚未引用本次冻结证据，请先确认 Wiki 整理")
    # A retried request must not recreate a candidate after the response was lost.
    key = fingerprint([tid, title, body, cases, reason,
                       [(p, pk.get_wiki_page(p)["revision"]) for p in pages]])
    for row in pk._connect().execute("""SELECT candidate_id,details FROM skill_origins
            WHERE kind='work' AND parent=?""", (tid,)):
        if json.loads(row["details"]).get("request") == key:
            return pk.get_candidate(row["candidate_id"])
    c=pk.create_candidate(pid,title=title,page_ids=pages,target_resource_type="skill",
        skill_body=body,validation_cases=cases,abstract=reason,proposed_by=actor,evidence_refs=sorted(refs))
    origin(c["id"],"work",tid,dict(actor=actor, request=key))
    return c


def step(pid, tid, actor, role, action, query="", skill_id="", reason="", receipt=""):
    import skill_retrieval
    task = task_for(pid,tid,actor,role)
    if task["status"]!="open" or task["knowledge_mode"]!="auto":
        raise pk.Conflict("动态检索仅适用于开放的 auto 工作任务")
    decision = None
    if action=="search":
        goal = skill_retrieval.clean(query)
        if not goal:
            raise pk.KnowledgeError("请提供简短的能力缺口")
        with closing(pk._connect()) as con:
            decision = select(con,pid,goal,"auto")
        decision.update(goal=goal)
    return _step(pid,tid,actor,role,action,decision,skill_id,skill_retrieval.clean(reason),receipt)


@pk.atomic_write
def _step(pid,tid,actor,role,action,decision,cid,reason,receipt):
    task = task_for(pid,tid,actor,role)
    if task["status"]!="open" or task["knowledge_mode"]!="auto":
        raise pk.Conflict("任务不可用")
    con = pk._connect()
    epoch = con.execute("SELECT max(epoch) FROM skill_boundaries WHERE task_id=?", (tid,)).fetchone()[0]
    if epoch is None:
        raise pk.Conflict("任务缺少初始边界")
    reply = dict(project_id=pid,task_id=tid,action=action)
    if action=="search":
        verify(con,pid,decision)
        receipt = pk._new_id("search")
        con.execute("UPDATE skill_searches SET outcome='superseded' WHERE task_id=? AND outcome='pending'",(tid,))
        con.execute("""INSERT INTO skill_searches(id,task_id,actor,epoch,decision,created_at)
            VALUES(?,?,?,?,?,?)""",(receipt,tid,actor,epoch,json.dumps(decision,ensure_ascii=False),pk._now()))
        return dict(reply,receipt=receipt,**decision)
    row = con.execute("""SELECT * FROM skill_searches WHERE id=? AND task_id=? AND actor=?
        AND epoch=? AND outcome='pending'""",(receipt,tid,actor,epoch)).fetchone()
    if not row:
        raise pk.Conflict("检索回执已失效，请重新 search")
    decision = json.loads(row["decision"])
    fetched = json.loads(row["fetched"])
    reply.update(receipt=receipt)
    if action in ("fetch","apply"):
        entry = next((s for s in decision["selected"] if s["id"]==cid),None)
        if not entry:
            raise pk.Conflict("该技能未被本次检索召回")
        skill = verify(con,pid,dict(mode="auto",selected=[entry]))[cid]
        reply.update(skill_id=cid,digest=skill["digest"])
        if action=="fetch":
            if cid not in fetched:
                con.execute("UPDATE skill_searches SET fetched=? WHERE id=?",(json.dumps(fetched+[cid]),receipt))
            return dict(reply,body=skill["body"],sources=skill["sources"])
        if cid not in fetched:
            raise pk.Conflict("请先 fetch 并核对适用条件")
    if action not in ("apply","skip") or not reason:
        raise pk.KnowledgeError("请说明采用或跳过的原因")
    count = con.execute("SELECT count(*) FROM task_events WHERE task_id=?",(tid,)).fetchone()[0]
    decision.update(selected=[entry] if action=="apply" else [],receipt=receipt,
                    action=action,actor=actor,reason=reason)
    bind(con,tid,decision,epoch+1,count)
    con.execute("UPDATE skill_searches SET outcome=? WHERE id=?",(action,receipt))
    return dict(reply,epoch=epoch+1,event_count=count)
