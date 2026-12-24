"""Versioned passage index, BM25, dense retrieval and rank fusion."""

from collections import Counter, defaultdict
import json
import math
import re
import numpy as np
import db
import library_resources as res
import knowledge_cloud as cloud


def terms(text):
    for word in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text.casefold()):
        if word[0].isascii():
            yield word
        else:
            yield from (word[i : i + 2] for i in range(len(word) - 1))
            if len(word) == 1:
                yield word


def recipe(opt):
    return json.dumps(
        [
            opt["size"],
            opt["overlap"],
            opt["split"],
            opt["embedding_model"],
            opt["strategy"],
        ]
    )


def dense(opt):
    return opt["strategy"] in ("vector", "hybrid") and opt["embedding_model"] != "local"


def enabled(opt, kind):
    return opt["wiki" if kind == "wiki" else "retrieve_docs"]


def chunks(row, opt):
    # Short-context BGE models need headroom for token expansion.
    if dense(opt) and opt["embedding_model"].startswith("BAAI/bge-large"):
        opt = dict(opt, size=min(280, opt["size"]), overlap=min(70, opt["overlap"]))
    return list(res.passages(row["body"], opt))


def reindex(lid, token):
    with db._cursor() as c:
        opt = res.options(c, lid)
        items = c.execute(
            "SELECT id,version,kind FROM kb_items WHERE library=?", (lid,)
        ).fetchall()
    signature = recipe(opt)
    for item in items:
        key = item["id"]
        with db._cursor() as c:
            if not current(c, lid, token):
                return
            if not enabled(opt, item["kind"]):
                c.execute("DELETE FROM kb_passages WHERE item=?", (key,))
                continue
            if c.execute(
                "SELECT 1 FROM kb_passages WHERE item=? AND version=? AND recipe=? LIMIT 1",
                (key, item["version"], signature),
            ).fetchone():
                continue
            r = c.execute(
                "SELECT * FROM kb_items WHERE id=? AND version=?",
                (key, item["version"]),
            ).fetchone()
            if not r:
                continue
            parts = chunks(r, opt)
        values = []
        for start in range(0, len(parts), 36):
            batch = parts[start : start + 36]
            encoded = [None] * len(batch)
            if dense(opt):
                with db._cursor() as c:
                    if not current(c, lid, token):
                        return
                svc = cloud.vectors(opt["embedding_model"])
                encoded = [
                    x.tobytes()
                    for x in svc.embed_documents(
                        [r["title"][:64] + "\n" + p for _, p in batch]
                    )
                ]
            values.extend(
                (
                    key,
                    r["version"],
                    signature,
                    offset,
                    text,
                    json.dumps(Counter(terms(text)), ensure_ascii=False),
                    vec,
                )
                for (offset, text), vec in zip(batch, encoded)
            )
        with db._cursor() as c:
            c.execute("BEGIN IMMEDIATE")
            if not current(c, lid, token):
                return
            c.execute("DELETE FROM kb_passages WHERE item=?", (key,))
            c.executemany("INSERT INTO kb_passages VALUES(?,?,?,?,?,?,?)", values)


def current(c, lid, token):
    return c.execute(
        "SELECT 1 FROM kb_jobs WHERE library=? AND kind='index' AND token=?",
        (lid, token),
    ).fetchone()


def rank_book(c, b, query, warnings, queries):
    opt = b["options"]
    model = opt["embedding_model"]
    lid = b["id"]
    signature = recipe(opt)
    ids = {}
    parts = []
    links = defaultdict(set)
    freq = Counter()
    q = set(terms(query))
    for item in c.execute("SELECT * FROM kb_items WHERE library=?", (lid,)):
        if not enabled(opt, item["kind"]):
            continue
        key = item["id"]
        meta = res.metadata(c, key)
        if query in {x.casefold() for x in meta["exclude"]}:
            continue
        names = [n.casefold() for n in [item["title"], *meta["aliases"], *meta["tags"]]]
        fields = Counter(terms(" ".join(names)))
        ids[key] = (item, meta, names, fields)
        for ref in json.loads(item["refs"]):
            links[key].add(ref)
            links[ref].add(key)
        stored = c.execute(
            "SELECT offset,content,terms,vector FROM kb_passages WHERE item=? AND version=? AND recipe=? ORDER BY offset",
            (key, item["version"], signature),
        ).fetchall()
        if stored:
            entries = [
                (
                    p["offset"],
                    p["content"],
                    Counter(json.loads(p["terms"])),
                    p["vector"],
                )
                for p in stored
            ]
        else:
            entries = [
                (offset, text, Counter(terms(text)), None)
                for offset, text in chunks(item, opt)
            ]
            if dense(opt):
                warnings.add(b["name"] + "：部分向量尚未就绪，未索引片段使用 BM25")
        for offset, text, counts, vec in entries:
            counts.update(fields)
            freq.update(counts.keys())
            parts.append((key, offset, text, counts, vec, sum(counts.values())))
    if not parts:
        return []
    titles = {r[0]["title"]: k for k, r in ids.items() if r[0]["kind"] == "wiki"}
    for key, (r, *_) in ids.items():
        if r["kind"] != "wiki":
            continue
        for name in re.findall(r"\[\[([^\]\n]+)\]\]", r["body"]):
            if name in titles:
                links[key].add(titles[name])
                links[titles[name]].add(key)
    query_vec = None
    if dense(opt) and any(p[4] for p in parts):
        if model not in queries:
            try:
                queries[model] = cloud.vectors(model).embed_query(query)
            except Exception:
                queries[model] = None
        query_vec = queries[model]
        if query_vec is None:
            warnings.add(b["name"] + "：查询向量不可用，已回退 BM25")
    n = len(parts)
    mean = max(1, sum(p[-1] for p in parts) / n)
    idf = {k: math.log(1 + (n - freq[k] + 0.5) / (freq[k] + 0.5)) for k in q}
    best = {}
    for key, offset, text, counts, vec, length in parts:
        item, meta, names, fields = ids[key]
        matched = q & counts.keys()
        bm = sum(
            idf[k] * counts[k] * 2.2 / (counts[k] + 1.2 * (0.25 + 0.75 * length / mean))
            for k in matched
        )
        exact = query in names
        bm += (
            2.0 * (query in text.casefold())
            + 3.0 * any(query in s for s in names)
            + 0.8 * len(q & fields.keys())
        )
        lex = bm / (bm + 3)
        sim = None
        if query_vec is not None and vec:
            sim = float(np.clip(query_vec @ np.frombuffer(vec, dtype=np.float32), 0, 1))
        elif not dense(opt) and opt["strategy"] != "keyword":
            sim = len(matched) / math.sqrt(max(1, len(q) * len(counts)))
        score = (
            lex
            if sim is None
            else sim
            if opt["strategy"] == "vector"
            else 0.46 * lex + 0.54 * sim
        )
        if exact:
            score = 1
        if score <= 0 or (key in best and score <= best[key]["score"]):
            continue
        best[key] = dict(
            id=key,
            library=lid,
            book=b["name"],
            team=b["owner"],
            title=item["title"],
            kind=item["kind"],
            version=item["version"],
            offset=offset,
            excerpt=text,
            score=score,
            refs=json.loads(item["refs"]),
            strategy=opt["strategy"],
            matched=sorted(matched)[:12],
            tags=meta["tags"],
            bm25=round(bm, 3),
            similarity=None if sim is None else round(sim, 4),
            model=model if sim is not None else "",
            exact=exact,
        )
    if not best:
        return []
    if opt["strategy"] == "hybrid" and query_vec is not None:
        fused = Counter()
        for channel in ("bm25", "similarity"):
            ranked = sorted(
                (i for i in best.values() if i[channel]), key=lambda i: -i[channel]
            )
            for pos, row in enumerate(ranked):
                fused[row["id"]] += 10 / (10 + pos)
        for key, row in best.items():
            row["rrf"] = round(fused[key] / 2, 4)
            if not row["exact"]:
                row["score"] = 0.8 * row["score"] + 0.2 * row["rrf"]
    ranked = sorted(best.values(), key=lambda r: -r["score"])
    if opt["rerank"]:
        top = ranked[:12]
        try:
            scores = cloud.rerank(
                query, [i["title"] + "\n" + i["excerpt"][:1200] for i in top]
            )
            for idx, r in enumerate(top):
                r["rerank"] = round(scores[idx], 4)
                if not r["exact"]:
                    r["score"] = 0.45 * r["score"] + 0.55 * scores[idx]
            for r in ranked[12:]:
                r["score"] *= 0.45
        except Exception:
            warnings.add(b["name"] + "：重排序不可用，保留初排结果")
    ranked.sort(key=lambda r: -r["score"])
    for row in ranked[:3]:
        if row["score"] < max(0.35, opt["threshold"]):
            continue
        for neighbor in links[row["id"]]:
            if neighbor in best and best[neighbor]["score"] < row["score"]:
                target = best[neighbor]
                target["score"] = min(1, target["score"] + 0.025)
                target["via"] = row["title"]
    result = []
    for hit in sorted(ranked, key=lambda r: -r["score"]):
        if hit["score"] < opt["threshold"]:
            continue
        hit["score"] = round(hit["score"], 4)
        seen = {hit["id"]}
        queue = [hit["id"]]
        hit["related"] = []
        for depth in (1, 2):
            frontier = []
            for key in queue:
                for other in sorted(links[key]):
                    if other in ids and other not in seen and len(hit["related"]) < 6:
                        seen.add(other)
                        frontier.append(other)
                        node = ids[other][0]
                        hit["related"].append(
                            dict(
                                id=other,
                                title=node["title"],
                                kind=node["kind"],
                                depth=depth,
                            )
                        )
            queue = frontier
        result.append(hit)
        if len(result) >= opt["limit"]:
            break
    return result
