"""Skill metadata only. Small-corpus BM25 + SiliconFlow cosine."""
from collections import Counter
from functools import lru_cache
import math
import os
import re
import sqlite3

import embedding
import task_trace

STOP = set("任务 项目 测试 处理 需要 验证 修复 如何 进行 使用 the and for to of in is".split())


def clean(text):
    text = re.sub(r"(?s)\x60{3}.*?(?:\x60{3}|\Z)", " ", task_trace.redact(text))
    text = re.sub(r"(?i)(?:https?://|[a-z]:\\|[\w.+-]+@)\S+|(?:密码|令牌|密钥)\s*[:：=]\s*\S+|[a-z0-9_-]{32,}", " ", text)
    return " ".join(text.split())[:240]


def tokens(text):
    for word in re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]+", re.sub("([a-z])([A-Z])",r"\1 \2",text)):
        parts = [word.lower()] if word.isascii() else [word[i:i+2] for i in range(len(word)-1)]
        yield from (w for w in parts if len(w)>1 and w not in STOP)


@lru_cache(maxsize=2)
def service(provider):
    return embedding.EmbeddingService(embedding.get_provider(provider))


def rank(skills, goal, semantic_goal=None):
    result = dict(mode="auto", selected=[], retrieval="empty", degraded=False)
    if not skills:
        return result
    docs = [[clean(s[k]) for k in ("title","scope","abstract")] for s in skills]
    counts = [Counter(tokens(" ".join([t,t,s,s,a]))) for t,s,a in docs]
    n = len(counts)
    avg = sum(sum(c.values()) for c in counts)/n or 1
    df = Counter(w for c in counts for w in c)
    query = set(tokens(clean(goal)))
    cosine = [None]*n
    provider = os.getenv("SKILL_EMBEDDING_PROVIDER") or os.getenv("EMBEDDING_PROVIDER") or "siliconflow"
    result.update(retrieval="bm25", degraded=True)
    short = clean(goal if semantic_goal is None else semantic_goal)
    if provider != "fake" and short:
        try:
            engine = service(provider)
            vectors = engine.embed_documents([" ".join(d).strip() or "-" for d in docs])
            scores = vectors @ engine.embed_query(short)
            if len(scores)==n and all(math.isfinite(v) for v in scores):
                cosine = [round(float(v),5) for v in scores]
                result.update(retrieval="bm25+embedding",model=engine.provider.model,degraded=False)
        except (embedding.EmbeddingError, OSError, sqlite3.Error, ValueError):
            pass  # Never include provider messages or keys in receipts.
    for s,fields,c,sim in zip(skills,docs,counts,cosine):
        hits = sorted(query.intersection(c))
        strong = query.intersection(tokens(" ".join(fields[:2])))
        if not strong and len(hits)<2 and (sim is None or sim<0.50):
            continue
        k = 1.2*(.25+.75*sum(c.values())/avg)
        bm = sum(math.log1p((n-df[w]+.5)/(df[w]+.5))*2.2*c[w]/(c[w]+k) for w in hits)
        score = .45*bm/(1+bm)+.55*max(0,sim or 0)
        result["selected"].append(dict(id=s["candidate_id"],digest=s["digest"],title=fields[0],
            scope=fields[1],abstract=fields[2],matched=hits[:10],bm25=round(bm,5),cosine=sim,score=round(score,6)))
    result["selected"].sort(key=lambda x:(-x["score"],x["id"]))
    result["selected"] = result["selected"][:3]
    return result
