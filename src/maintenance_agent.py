"""Task-scoped maintenance sessions. Only previews and inert candidates persist."""
from contextlib import closing
import difflib
import json
import os
import time
from threading import RLock
import evolution
import project_knowledge as pk
import skill_retrieval
import task_digest as td
import task_trace
import wiki_maintenance
import wiki_skill
import wiki_skill_loop as loop
import skill_revision

_sessions={}
_lock=RLock()


def tasks(pid,tid):
    with closing(pk._connect()) as con:
        rows=con.execute("""SELECT t.id,t.title,t.outcome,t.completion_summary,c.status FROM project_tasks t
          JOIN task_consolidations c ON t.id=c.task_id WHERE t.project_id=? AND t.task_kind='work'
          AND t.status='done' AND c.status!='excluded'
          AND c.rowid <= (SELECT rowid FROM task_consolidations WHERE task_id=?) ORDER BY c.rowid DESC""",(pid,tid))
        return {r[0]:dict(title=task_trace.redact(r[1]),outcome=r[2],
                summary=task_trace.redact(r[3] or "")[:600],status=r[4]) for r in rows}


def raw(pid,key,*,describe=False):
    trace=task_trace.get(pid,key)
    data={}
    for item in trace["raw"]:
        row,text=loop._read_raw(pid,item["id"])
        if row["task_id"]!=key or row["content_digest"]!=item["content_digest"]:
            raise pk.Conflict("原始证据已变化")
        data[item["id"]]=dict(task=key,kind=item["source_type"],text=skill_revision.evidence_excerpt(text), truncated=len(text)>16000)
        if describe:
            data[item["id"]]["summary"]=task_trace.redact(row["summary"] or "")[:300]
    return data


def packet(pid,tid,selection):
    catalog={p["id"]:p for p in loop._eligible_pages(pid)}
    pages={}
    for key,rev in selection["pages"].items():
        page=catalog.get(key)
        if not page or page["revision"]!=rev:
            raise pk.Conflict("来源页已变更或不可用")
        pages[key]={k:page[k] for k in ("title","revision","source_refs","body","edges")}
        pages[key]["maintenance"]=True
    allowed=tasks(pid,tid)
    evidence={}
    failed=[]
    for key in selection["tasks"]:
        if key not in allowed:
            raise pk.Forbidden("只能引用本项目本轮及此前的冻结工作证据")
        evidence.update(raw(pid,key))
        failed.extend(e["raw_id"] for e in task_trace.get(pid,key)["events"] if e["kind"]=="test" and e["exit_code"])
    task={k:v for k,v in allowed[tid].items() if k!="status"}
    return dict(task=task,pages=pages,evidence=evidence,failed_refs=failed,route=selection)


def _review_links(pages, op):
    """Citations in new text must correspond to reviewed edges."""
    text = "\n".join([op.body, *(edit.text for edit in op.edits)])
    existing = pages.get(op.page_id, {}).get("edges", {})
    linked = {target for targets in existing.values() for target in targets}
    seen = set()
    for link in op.links:
        if link.target in seen:
            raise pk.KnowledgeError("同一个目标页只保留一条证据最充分的关系")
        if link.target in linked:
            raise pk.KnowledgeError("该目标已有关系。本操作只追加，不可重复或叠加不同判定，请保留原边并在正文说明新证据。")
        seen.add(link.target)
        if link.kind == "extends" and op.page_id in pages[link.target]["edges"].get("extends", []):
            raise pk.KnowledgeError("不能互相扩展，请核对关系方向")
    missing = sorted(key for key in set(pages) - {op.page_id} - linked - seen if key in text)
    if missing:
        raise pk.KnowledgeError("正文引用了其他页，请在同一操作添加有依据的 links 或去掉无依据引用：" + ", ".join(missing))


def wiki_preview(pid,tid,actor,session,data):
    changes=data.get("changes")
    if not isinstance(changes,list) or not 1<=len(changes)<=5:
        raise pk.KnowledgeError("changes 需要 1 至 5 项")
    selection=session["selection"]
    if tid not in selection["tasks"]:
        raise pk.KnowledgeError("先用 read_raw 阅读本次材料")
    inputs=packet(pid,tid,selection)
    ops=[td._checked(inputs,c) for c in changes]
    targets=set()
    diffs=[]
    for op in ops:
        _review_links(inputs["pages"], op)
        if op.op=="skip" and len(ops)>1:
            raise pk.KnowledgeError("skip 只能单独提交")
        if op.op!="skip" and not any(inputs["evidence"][ref]["task"]==tid for ref in op.source_refs):
            raise pk.KnowledgeError("每个变化都需要本次任务证据")
        key=op.page_id or op.title.casefold()
        if key in targets:
            raise pk.KnowledgeError("同一页请合并为一次变更")
        targets.add(key)
        before=inputs["pages"].get(op.page_id,{}).get("body","")
        diffs.append("\n".join(difflib.unified_diff(before.splitlines(),td.edited_body(before,op).splitlines(),
                      fromfile=key or "before",tofile="after",lineterm="")))
    normalized=[o.model_dump() for o in ops]
    preview=dict(id=pk._new_id("tp"),origin="subagent",task_id=tid,selection=selection,
        change=normalized[0],changes=normalized,diff="\n".join(diffs),warnings=["请核对每项变更和历史来源，整批审批"],
        input_digest=pk._digest(json.dumps(inputs,sort_keys=True)),maintenance_pages=list(inputs["pages"]),
        evidence_ids={key:key for key in inputs["evidence"]},page_ids={key:key for key in inputs["pages"]},
        retained_refs=inputs["pages"].get(ops[0].page_id,{}).get("source_refs",[]),
        reads=session["reads"])
    return td.store_preview(tid,actor,preview)


def http_bench(pid):
    import project_policy
    if project_policy.evaluator(pid) in ("dsh.workshop.http_bench:evaluate","http_bench:evaluate"):
        import importlib
        return importlib.import_module(project_policy.evaluator(pid).split(":")[0])


@pk.atomic_write
def skill_candidate(pid,tid,actor,session,data):
    current=next((r for r in evolution._read(pk._connect(),pid) if r["task_id"]==tid),None)
    if not current or current["state"]!="wiki_applied":
        raise pk.Conflict("已经处理，请核对待办")
    page=current["proposals"][-1]
    key=page["page_id"]
    read=session["selection"]["pages"]
    if any(read.get(p["page_id"])!=p["revision"] for p in page["pages"] or [page]) or not any(
            r["action"]=="impact" for r in session["reads"]):
        raise pk.Conflict("请先 read_page 读取本次审核页，再 impact 核对技能历史")
    packet(pid,tid,session["selection"])
    if data.get("decision","propose") not in ("propose","defer"):
        raise pk.KnowledgeError("只能提案或暂缓")
    if data.get("decision")=="defer":
        reason=task_trace.redact(str(data.get("reason",""))).strip()[:1200]
        if not reason:
            raise pk.KnowledgeError("请说明暂缓理由")
        evolution._defer(pid,tid,page,actor,reason)
        return dict(decision="defer",reason=reason,next_action="refresh" if page["refresh_skills"] else None)
    cases=session["cases"]
    bench=http_bench(pid)
    if bench:
        try:
            if isinstance(data.get("body"),dict):
                data["body"]=json.dumps(data["body"],separators=(",",":"))
            rules=bench.policy(data.get("body"))
            if not rules:
                raise ValueError("empty policy")
        except (ValueError,TypeError):
            raise pk.KnowledgeError("需要符合约定的 HTTP 策略 JSON，角色键仅 monitor、article、download")
    with closing(pk._connect()) as conn:
        active={s["title"]:s for s in wiki_skill.available(conn,pid)}
    stale={name:s for name,s in active.items() if s["stale"] and key in s["sources"]}
    if stale and (data.get("title") not in stale or not set(stale[data["title"]]["sources"])<=set(data.get("pages",[]))):
        raise pk.Conflict("修订须沿用同名技能和全部原来源")
    if bench and data.get("title") in stale:
        previous=stale[data["title"]]["body"]
        if bench.equivalent(previous, data["body"]):
            # Preserve the digest for revalidation even if defaults or key order changed.
            data["body"]=previous
    refs=[r["id"] for r in task_trace.get(pid,tid)["raw"]]
    c=loop._create_candidate(pid,actor,data,{k:k for k in read},[],active,cases,refs,tid,(key,page["revision"]),policy=bool(bench))
    return dict(decision="propose",candidate_id=c["id"],title=c["title"],body=c["trial"]["body"],
                cases=cases,baseline_id=c["trial"]["baseline_id"],next_action="preview_validation")


def _rank(items,query):
    if not query.strip():
        raise pk.KnowledgeError("提供查询短语")
    docs=[dict(candidate_id=k,title=v["title"],scope="",abstract="",digest=pk._digest(v["title"])) for k,v in items.items()]
    return skill_retrieval.rank(docs,query)


def step(pid,tid,actor,role,session,action,data):
    now=time.monotonic()
    key=(pid,tid,actor,role,session)
    with _lock:
        for old in list(_sessions):
            if _sessions[old]["expires"]<now:
                del _sessions[old]
        if action=="begin":
            if data.get("consent") is not True or key in _sessions:
                raise pk.Forbidden("需要独立授权且不得重复启动")
            item=evolution.item(pid,tid)
            valid=("pending","counterexample_review","reuse_observed","wiki_rejected") if role=="wiki" else ("wiki_applied",)
            if not item or item["state"] not in valid:
                raise pk.Conflict("当前工作任务尚未满足维护条件，或已有提案")
            cases=[]
            if role=="skill":
                cases=loop._cases(data.get("cases"))
                if set(cases)&{e.get("check") for e in task_trace.get(pid,tid)["events"]}:
                    raise pk.Conflict("工作检查不得用于独立验证")
                if http_bench(pid) and tuple(cases) not in (http_bench(pid).VALIDATION, http_bench(pid).GROWTH_VALIDATION):
                    raise pk.KnowledgeError("需要完整的 HTTP 独立验证集")
            _sessions[key]=dict(expires=now+300,cases=cases,selection=dict(tasks=[],pages={}),
                                reads=[],lock=RLock(),count=0,done=False)
            return dict(ok=True)
        run=_sessions.get(key)
    if not run:
        raise pk.Forbidden("无有效委派")
    with run["lock"]:
        run["count"]+=1
        if run["done"] or run["count"]>16:
            raise pk.Conflict("本次委派已结束")
        if action=="submit":
            if not isinstance(data,dict):
                raise pk.KnowledgeError("提案必须是 JSON 对象")
            if not run["reads"] or run["reads"][0]["action"]!="overview":
                raise pk.Conflict("先查看 overview")
            output=(wiki_preview if role=="wiki" else skill_candidate)(pid,tid,actor,run,data)
            run["done"]=True
            return dict(ok=True,role=role,task_id=tid,result=output,reads=run["reads"])
        target=str(data.get("id") or "")
        query=skill_retrieval.clean(str(data.get("query","")))
        result=_read(pid,tid,role,run,action,target,query)
        run["reads"].append(dict(action=action,id=target,query=query))
        return dict(ok=True,data=result)


def _read(pid,tid,role,run,action,target,query):
    if not run["reads"] and action!="overview":
        raise pk.KnowledgeError("先查看 overview")
    pages={p["id"]:p for p in loop._eligible_pages(pid)}
    selection=run["selection"]
    history=tasks(pid,tid)
    if tid not in history:
        raise pk.Forbidden("任务已不可用")
    if action=="overview":
        item=evolution.item(pid,tid)
        result=dict(task_id=tid,task=history[tid],index=[dict(id=k,title=p["title"],revision=p["revision"],
            summary=task_trace.redact(p["body"])[:100]) for k,p in list(pages.items())[:50]])
        if role=="wiki":
            recent={r["task_id"]:r["proposals"][-1] for r in evolution.queue(pid)
                    if r["task_id"] in history and r["proposals"]}
            result["log"]=[dict(task_id=k,title=r["title"],state=r["status"],summary=r["summary"][:180],
                           page=recent.get(k,{}).get("page_id"),
                           reason=task_trace.redact((recent.get(k,{}).get("observation") or {}).get("reason",""))[:180])
                           for k,r in list(history.items())[1:11]]
        else:
            proposal=item["proposals"][-1]
            result["required_page"]=proposal["page_id"]
            result["approved_pages"]=[dict(id=p["page_id"],revision=p["revision"])
                                      for p in proposal["pages"] or [proposal]]
            if http_bench(pid):
                result["HTTP"]=http_bench(pid).POLICY_HELP.replace("只提交当前角色的配置补丁，原有角色自动保留。","提交完整角色策略。")
        return result
    if action=="search_wiki":
        return _rank(pages,query)
    if action in ("read_page","follow"):
        if target not in pages:
            raise pk.NotFound("不可用的团队页")
        p=pages[target]
        graph=pk.wiki_navigation(pages)
        edges=graph[target]
        if action=="follow":
            return dict(outgoing=edges,incoming=[dict(id=k,kind=kind) for k,v in graph.items()
                for kind,ids in v.items() if target in ids][:40])
        selection["pages"][target]=p["revision"]
        return dict(id=target,title=p["title"],revision=p["revision"],edges=edges,body=task_trace.redact(p["body"]))
    if action=="impact":
        return dict(active=[{k:s[k] for k in ("candidate_id","title","body","stale","sources")}
                            for s in wiki_skill.active_skills(pid)][:16],
                    history=task_trace.redact(wiki_skill.impact_text(pid))[-2500:])
    if role=="wiki":
        if action=="read_raw":
            target=target or tid
            if target not in history:
                raise pk.Forbidden("仅限本项目的已冻结历史工作任务")
            result=raw(pid,target,describe=True)
            if target not in selection["tasks"]:
                selection["tasks"].append(target)
            return dict(task_id=target,task=history[target],evidence=result)
        if action=="search_raw":
            ranked=_rank({k:v for k,v in history.items() if k!=tid},query)
            words=set(skill_retrieval.tokens(query))
            # Historical evidence stays local. Only titles participate in embedding.
            matches=[]
            for k,v in list(history.items())[1:51]:
                if any(s["id"]==k for s in ranked["selected"]):
                    continue
                try:
                    material=" ".join(e["text"] for e in raw(pid,k).values())
                except pk.KnowledgeError:
                    continue
                score=len(words.intersection(skill_retrieval.tokens(v["summary"]+" "+material)))
                if score:
                    matches.append((score,k))
            for _,k in sorted(matches,reverse=True)[:max(0,6-len(ranked["selected"]))]:
                ranked["selected"].append(dict(id=k,title=history[k]["title"],match="local"))
            return ranked
        if action=="lint":
            by_path={p["path"]:k for k,p in pages.items()}
            return [dict(kind=issue["kind"],page_id=by_path[issue["path"]]) for issue in pk.lint(pid,record=False)["issues"]
                    if issue.get("path") in by_path][:25]
    raise pk.Forbidden("该角色不允许此操作")
