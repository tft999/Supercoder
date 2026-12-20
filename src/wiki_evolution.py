"""Read-only page history. Evidence bytes are loaded only on explicit selection."""
from contextlib import closing
import difflib
import json

import project_knowledge as pk

LIMIT = 65536


def read_source(row):
    root = pk._content_root().resolve()
    folder = root / "projects" / row["project_id"] / "raw" / row["id"]
    path = (root / row["content_path"]).resolve()
    if path.parent != folder or not path.is_file() or path.stem != "source":
        raise pk.NotFound("本地证据缺失或路径无效")
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
        digest.update(data)
        for chunk in iter(lambda: stream.read(LIMIT), b""):
            digest.update(chunk)
    if "sha256:" + digest.hexdigest() != row["content_digest"]:
        raise pk.Conflict("本地文件摘要不符，已停止展示")
    return dict(id=row["id"], text=data[:LIMIT].decode("utf8", "replace"),
                truncated=len(data) > LIMIT, digest=row["content_digest"])


def inspect(pid, page_id, viewer, raw_id=""):
    page = pk.get_wiki_page(page_id, viewer=viewer)
    if page["project_id"] != pid:
        raise pk.NotFound("项目不匹配")
    with closing(pk._connect()) as conn:
        bases = {row["revision"]:row["body"] for row in conn.execute(
            "SELECT revision,body FROM wiki_bases WHERE page_id=? AND revision<?", (page_id,page["revision"]))}
        bases[page["revision"]] = page["body"]
        versions = []
        for rev, body in sorted(bases.items(), reverse=True):
            diff = ""
            if rev-1 in bases:
                diff = "\n".join(difflib.unified_diff(bases[rev-1].splitlines(), body.splitlines(),
                                                       fromfile=f"r{rev-1}", tofile=f"r{rev}", lineterm=""))
            versions.append(dict(revision=rev, diff=diff, body=body))
        by_rev = {v["revision"]:v for v in versions}
        for row in conn.execute("""
            SELECT p.*, t.title, c.packet FROM task_proposals p
            JOIN project_tasks t ON p.task_id=t.id JOIN task_consolidations c ON c.task_id=t.id
            WHERE t.project_id=? AND p.status='applied'""", (pid,)):
            saved=json.loads(row["result"])
            match=next(((i,r) for i,r in enumerate(saved.get("pages",[saved])) if r.get("page_id")==page_id),None)
            if not match:
                continue
            idx,result=match
            version = by_rev.get(result["revision"])
            if version is None:
                continue
            preview = json.loads(row["preview"])
            change = preview.get("changes",[preview["change"]])[idx]
            observation = result.get("observation",{})
            route = preview.get("route") or {}
            version.update(evidence_kind=observation.get("kind"),counterexample=observation.get("counterexample",False),
                           maintenance_count=len(route.get("paths",preview.get("maintenance_pages",[]))),
                           hops=max((len(p) for p in route.get("paths",{}).values()),default=0))
            version.update(task=row["title"], task_id=row["task_id"], reason=change["reason"],
                           origin=preview["origin"], links=change["links"], op=change["op"],
                           refs=change["source_refs"], aliases=preview.get("evidence_ids", {}),
                           verification=json.loads(row["packet"])["verification"],
                           actor=row["decision_by"], date=row["decided_at"])
        refs = set(page["source_refs"])
        sources = []
        selected = None
        for row in conn.execute("""
            SELECT r.id,r.project_id,r.content_path,r.content_digest,r.task_id,r.summary,r.source_type,
                   r.source_version,t.title,e.kind,e.seq,e.run_id FROM raw_sources r
            LEFT JOIN project_tasks t ON t.id=r.task_id AND t.project_id=r.project_id
            LEFT JOIN task_events e ON e.raw_id=r.id AND e.task_id=t.id
            WHERE r.project_id=? AND (r.id IN (SELECT value FROM json_each(?)) OR
              (e.raw_id IS NOT NULL AND t.id IN
                (SELECT task_id FROM raw_sources WHERE project_id=? AND id IN (SELECT value FROM json_each(?)))))
            ORDER BY r.rowid""", (pid,json.dumps(list(refs)),pid,json.dumps(list(refs)))):
            sources.append(dict(id=row["id"], task_id=row["task_id"], task=row["title"],
                                label=row["summary"] or row["source_type"], kind=row["kind"],
                                run=row["run_id"], seq=row["seq"], cited=row["id"] in refs))
            if row["id"] == raw_id:
                selected = read_source(row)
        if raw_id and not selected:
            raise pk.NotFound("当前页面未关联该证据")
        return dict(versions=versions, sources=sources, selected=selected)



def annotate(pid, pages):
    """Small graph labels only. Keep raw bodies and proposal details out of the catalog."""
    visible = {page["id"]: page for page in pages}
    with closing(pk._connect()) as conn:
        for row in conn.execute("""
            SELECT t.title,p.result,p.preview
            FROM task_proposals p JOIN project_tasks t ON t.id=p.task_id
            WHERE t.project_id=? AND p.status='applied' ORDER BY p.rowid""", (pid,)):
            result,preview=json.loads(row["result"]),json.loads(row["preview"])
            for r,c in zip(result.get("pages",[result]),preview.get("changes",[preview["change"]])):
                page=visible.get(r["page_id"])
                if page is not None:
                    page.setdefault("steps", []).append(dict(task=row["title"],rev=r["revision"],count=len(c["source_refs"])))
