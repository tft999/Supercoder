"""Bounded, reviewable maintenance context. Never creates execution receipts."""
from collections import defaultdict
from contextlib import closing
import json
import re

import project_knowledge as pk
import skill_retrieval


def retrieve(pid, frozen, pages, blocked, saved=None):
    with closing(pk._connect()) as conn:
        catalog = {r["id"]:dict(r) for r in conn.execute("""
            SELECT id,title,revision,topic_key,tags_json,aliases_json,edges_json,content_digest
            FROM wiki_pages WHERE project_id=? AND access='team' AND authority!='personal'
            AND memory_scope='long_term' AND status IN ('draft','reviewed') ORDER BY id""",
            (pid,)) if r["id"] not in blocked}
    stamp = pk._digest(json.dumps(catalog,sort_keys=True))
    if saved is not None:
        # Approval rechecks the exact snapshot without calling the embedder under a write lock.
        if stamp!=saved["catalog"] or not set(saved["paths"])<=catalog.keys():
            raise pk.Conflict("团队 Wiki 已变化，请重新预览")
        route = saved
    else:
        docs = [dict(candidate_id=k,title=r["title"],digest=r["content_digest"],
                     scope=" ".join([r["topic_key"] or "",*json.loads(r["tags_json"]),*json.loads(r["aliases_json"])]),
                     abstract="") for k,r in catalog.items()]
        ranked = skill_retrieval.rank(docs,frozen["title"]+" "+frozen["summary"],frozen["title"])
        paths = {k:[] for k in pages if k in catalog}
        for hit in ranked["selected"]:
            paths.setdefault(hit["id"],[])
        if len(catalog)<=3:
            for key in catalog:
                paths.setdefault(key,[])
        graph = defaultdict(list)
        for key,r in catalog.items():
            for kind,targets in json.loads(r["edges_json"]).items():
                if kind not in ("criticizes","supports","extends"):
                    continue
                for target in targets:
                    if target in catalog:
                        graph[key].append((kind,target,"out"))
                        graph[target].append((kind,key,"in"))
        frontier = list(paths)
        for _ in range(2):
            following = []
            for key in frontier:
                for kind,target,direction in sorted(graph[key],key=lambda x:(x[0]!="criticizes",x)):
                    if target not in paths and len(paths)<8:
                        paths[target]=paths[key]+[dict(source=key,target=target,kind=kind,direction=direction)]
                        following.append(target)
            frontier = following
        route = dict(catalog=stamp,paths=paths,ranking=ranked)
    for key in route["paths"]:
        page=pk.get_wiki_page(key)
        if (page["project_id"]!=pid or page["access"]!="team" or page["authority"]=="personal"
                or page["revision"]!=catalog[key]["revision"] or page["status"] not in ("draft","reviewed")
                or page["memory_scope"]!="long_term"):
            raise pk.Conflict("维护页范围已变化")
        if key not in pages:
            pages[key]={k:page[k] for k in ("revision","title","body","source_refs","edges")}
            pages[key]["maintenance"]=True
    return route


def history(pid, pages):
    """Retain approved observations across tasks, including conflicting ones."""
    result=defaultdict(list)
    with closing(pk._connect()) as con:
        for row in con.execute("""SELECT p.result,p.task_id FROM task_proposals p
            JOIN project_tasks t ON t.id=p.task_id WHERE t.project_id=? AND p.status='applied'
            ORDER BY p.rowid""",(pid,)):
            entry=json.loads(row[0])
            for change in entry.get("pages",[entry]):
                key=change.get("page_id")
                if key in pages and change.get("observation"):
                    result[key].append(dict(task_id=row[1],revision=change["revision"],**change["observation"]))
    return dict(result)


def verify(packet,op,after):
    if op.op=="skip":
        return
    if op.op=="create":
        norm=lambda text:re.sub(r"\s+","",text.casefold())
        if any(norm(p["title"])==norm(op.title) or norm(p["body"])==norm(after)
               for p in packet["pages"].values()):
            raise pk.KnowledgeError("已有相同标题或正文，请改用 update 或 skip")
    if op.op=="update":
        if not op.edits and not op.rewrite:
            raise pk.KnowledgeError("使用 edits 局部修改，或明确指定 rewrite=true 整合全文，保留反例")
        old=packet["pages"][op.page_id]["body"]
        if op.rewrite and after.strip()==old.strip():
            raise pk.KnowledgeError("修订未改变正文")
        if sum(len(e.anchor) for e in op.edits if e.action=="replace")>len(old)*.5:
            raise pk.KnowledgeError("替换范围过大，请局部修订并保留历史依据")
        if any(line.strip() and "反例" in line and line.strip() not in after
               for line in old.splitlines()):
            raise pk.KnowledgeError("请保留原反例记录，在后文注明边界变化")
    if op.evidence_kind=="counterexample" and packet["task"]["outcome"]=="failure":
        if not set(op.source_refs).intersection(packet.get("failed_refs",[])):
            raise pk.KnowledgeError("失败反例必须引用本次失败检查，证据不足可跳过")
