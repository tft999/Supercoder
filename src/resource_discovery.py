"""Permission-scoped resource discovery. Never index document bodies, prompts or conversations."""

from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import numpy as np
import json
import math
import os
import re
import threading
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

import db
import embedding
import library
import space_ipd
import space_model
import resource_identity
import resource_policy as policy
from library import Input, User, rows
from library_retrieval import terms

router = APIRouter(prefix="/desk/resources")
MODEL = "BAAI/bge-small-zh-v1.5"
KINDS = {
    "skill": "Skill",
    "prompt": "Prompt 提示词",
    "mcp": "MCP 工具",
    "agent": "Agent 智能体 配置",
    "knowledge": "知识库",
}
STOP = set(
    "帮我 请帮 一个 一下 如何 需要 进行 关于 查找 推荐 相关 项目 这个 有没 有没有 我想 使用 适合 哪些 资源 实现".split()
)
# Offline vocabulary for exact enterprise terminology, including the cold-start path.
ALIASES = (
    ("代码风格", "编码规范", "代码规范", "coding style"),
    ("代码审查", "代码评审", "code review"),
    ("回滚", "回退", "rollback"),
    ("边界测试", "边界验证", "边界检查"),
    ("幂等", "防重复提交", "防重"),
    ("提示词", "prompt"),
)


class Query(Input):
    query: str = Field(default="", max_length=300)
    scope: Literal["available", "market"] = "available"
    project: str = ""
    limit: int = Field(default=12, ge=1, le=100)
    intent: Literal["search", "recommend"] = "search"
    kind: Literal["", "knowledge", "skill", "mcp", "prompt", "agent"] = ""
    team: str = ""
    resource: str = Field(default="", max_length=100)
    capabilities_only: bool = False
    starred: bool = False


class LocalProvider(embedding.BGEProvider):
    name = "desk-resource-local"

    def query_text(self, query):
        return query


_lock = threading.Lock()
_encoder = None
_state = "idle"


def warmup():
    global _state

    def load():
        global _encoder, _state
        try:
            from sentence_transformers import SentenceTransformer

            provider = LocalProvider(MODEL, 512)
            provider._model = SentenceTransformer(
                MODEL, device="cpu", local_files_only=True
            )
            _encoder = provider
            _state = "ready"
        except Exception:
            _state = "unavailable"

    with _lock:
        if _state == "idle":
            if os.getenv("DESK_RESOURCE_VECTOR", "local") == "off":
                _state = "off"
            else:
                _state = "warming"
                threading.Thread(target=load, daemon=True, name="resource-bge").start()


_inference = threading.Lock()


def vectors(texts):
    # Content-addressed public/authorised descriptions. Query text is never stored.
    keys = [
        embedding.cache_key(_encoder.name, MODEL, 512, "document", t) for t in texts
    ]
    unique = dict(zip(keys, texts))
    found = {}
    with closing(
        sqlite3.connect(Path(db.DB_PATH).parent / "resource-vectors.db", timeout=2)
    ) as cache:
        cache.execute(
            "CREATE TABLE IF NOT EXISTS descriptions(key TEXT PRIMARY KEY, vector BLOB NOT NULL)"
        )
        for pos in range(0, len(keys), 500):
            batch = keys[pos : pos + 500]
            for key, blob in cache.execute(
                "SELECT key,vector FROM descriptions WHERE key IN ("
                + ",".join("?" for _ in batch)
                + ")",
                batch,
            ):
                found[key] = np.frombuffer(blob, dtype=np.float32)
        missing = [k for k in unique if k not in found]
        if missing:
            matrix = _encoder.embed([unique[k] for k in missing])
            with cache:
                cache.executemany(
                    "INSERT OR REPLACE INTO descriptions VALUES(?,?)",
                    [(k, v.tobytes()) for k, v in zip(missing, matrix)],
                )
            found.update(zip(missing, matrix))
    return np.vstack([found[k] for k in keys])


def similarity(query, texts):
    warmup()
    if _state != "ready":
        return None, _state
    try:
        with _inference:
            return vectors(texts) @ _encoder.embed([query])[0], "hybrid"
    except Exception:
        return None, "unavailable"


def snapshot(user, body):
    with db._cursor() as c:
        c.execute("BEGIN")
        return collect(c, user, body)


def collect(c, user, body, *, include_personal=False):
    """Authoritative discovery scope within the caller's read transaction."""
    books = library.visible(c, user)
    selected = set()
    context = None
    picks = set()
    if body.project:
        space_model.environment(c, user, body.project)
        context = space_ipd.linked(c, user, body.project)
        selected = {b["id"] for b in space_model.scoped(c, user, books, body.project)}
        if context:
            picks = {
                r[0]
                for r in c.execute(
                    "SELECT resource FROM managed_picks WHERE project_id=? AND phase=?",
                    (context["project_id"], context["phase"]),
                )
            }
    market = body.scope == "market"
    stars = (
        {
            r[0]
            for r in c.execute(
                "SELECT listing FROM kb_listing_stars WHERE username=?", (user,)
            )
        }
        if body.starred
        else set()
    )
    visible = {b["id"]: b for b in books}
    resources = []
    listed = set()
    # Only public listing metadata can be used before approval.
    for r in rows(
        c,
        """SELECT p.id,i.resource_id,p.title,p.description,p.tags,p.example,p.revision version,
        p.library,l.team,t.name owner FROM kb_listings p JOIN kb_libraries l ON l.id=p.library
        JOIN resource_identities i ON i.source='knowledge' AND i.source_id=l.id
        JOIN kb_teams t ON t.id=l.team WHERE p.live=1 AND NOT EXISTS(
        SELECT 1 FROM market_blocks b WHERE b.kind='library' AND b.resource=l.id) ORDER BY p.updated DESC""",
    ):
        lid = r.pop("library")
        listed.add(lid)
        r.update(
            kind="knowledge",
            action="open" if lid in visible else "apply",
            route="lib/" + lid + "/doc"
            if lid in visible
            else "market/resource/" + r["id"],
            selected=lid in selected,
            picked=lid in picks,
        )
        if not market and lid in visible:
            b = visible[lid]
            r["extra"] = " ".join([b["name"], b["options"].get("description", "")])
        resources.append(r)
    if not market:
        for lid, b in visible.items():
            if lid in listed or (b["kind"] == "personal" and not include_personal):
                continue
            resources.append(
                dict(
                    id=lid,
                    resource_id=b["resource_id"],
                    personal=b["kind"] == "personal",
                    title=b["name"],
                    description=b["options"].get("description", ""),
                    team=b["team"],
                    owner=b["owner"],
                    kind="knowledge",
                    action="open",
                    route="lib/" + lid + "/doc",
                    selected=lid in selected,
                    picked=lid in picks,
                )
            )
    chosen = {
        item["id"]: item["version"] for item in policy.effective(c, user, body.project)
    }
    for r in policy.offered(c, user, market=market):
        enabled = chosen.get(r["id"])
        active = bool(enabled)
        config = json.loads(r.pop("config") or "{}")
        r.update(
            title=r.pop("name"),
            tags=" ".join(config.get("tags", [])),
            phases=config.get("phases", []),
            action="enabled" if active and enabled == r["version"] else "review",
            selected=active,
            picked=r["id"] in picks,
            route=("market/resource/" if market else "skills/") + r["id"],
        )
        resources.append(r)
    for r in resources:
        source = "knowledge" if r["kind"] == "knowledge" else "team"
        r.update(
            resource_identity.identity(
                r["resource_id"], source, r["kind"], r.get("version")
            )
        )
    return context, [
        r
        for r in resources
        if (not body.resource or body.resource in (r["id"], r["resource_id"]))
        and (not body.kind or body.kind == r["kind"])
        and (not body.starred or r["id"] in stars)
        and (not body.capabilities_only or r["kind"] != "knowledge")
        and (not body.team or body.team == r["team"])
        and (body.intent != "recommend" or not r["selected"])
    ]


def fields(r):
    return " ".join(
        filter(
            None,
            [
                r["title"],
                r["description"],
                r.get("tags"),
                r.get("example"),
                r.get("extra"),
            ],
        )
    )


def tokenize(text):
    clean = re.sub(r"(?i)\bc\+\+", "cplusplus", text)
    return Counter(t for t in terms(clean.replace("_", " ")) if t not in STOP)


def rank(context, records, body):
    query = body.query.strip().casefold()
    phase = (context or {}).get("phase")
    stack = set(tokenize((context or {}).get("stack", "")))
    texts = [fields(r) for r in records]
    counts = [
        tokenize(
            " ".join(
                [text, r["owner"], KINDS[r["kind"]], *r.get("phases", []), r["title"]]
            )
        )
        for text, r in zip(texts, records)
    ]
    n = len(records)
    if not n:
        return [], "empty"
    freq = Counter(k for doc in counts for k in doc)
    mean = max(1, sum(sum(d.values()) for d in counts) / n)
    words = set(tokenize(query))
    if len(query) == 1 or (len(query) < 3 and query.isascii()):
        words = set()
    aliases = {a for group in ALIASES if any(b in query for b in group) for a in group}
    sims, mode = (
        similarity(query, texts)
        if query and words
        else (None, "context" if not query else "keyword")
    )
    evidence = []
    for idx, (r, doc) in enumerate(zip(records, counts)):
        text = texts[idx].casefold()
        exact = bool(
            query
            and (
                query in text
                or query in r["owner"].casefold()
                or query in KINDS[r["kind"]].casefold()
                or query in r.get("phases", [])
            )
        )
        alias = any(a in text for a in aliases)
        common = words & doc.keys()
        bm = sum(
            math.log(1 + (n - freq[t] + 0.5) / (freq[t] + 0.5))
            * doc[t]
            * 2.2
            / (doc[t] + 1.2 * (0.25 + 0.75 * sum(doc.values()) / mean))
            for t in common
        )
        sim = float(sims[idx]) if sims is not None else 0
        tag = bool(words & set(tokenize(r.get("tags", ""))))
        matched = phase and phase in r.get("phases", [])
        tech = sorted(stack & tokenize(text).keys())
        own = context and context["team"] == r["team"]
        if query:
            if not (exact or alias or common or sim >= 0.55):
                continue
        elif not body.resource and not (r["picked"] or matched or tech or own):
            continue
        why = []
        if exact:
            why.append("名称或场景命中" if not tag else "标签命中")
        elif alias:
            why.append("同义术语")
        elif sim >= 0.55:
            why.append("语义相近")
        elif common:
            why.append("匹配 " + "、".join(sorted(common)[:2]))
        if r["picked"]:
            why.append(phase + "阶段指定")
        elif matched:
            why.append("适用" + phase + "阶段")
        if tech:
            why.append("技术栈 " + "、".join(tech[:2]).replace("cplusplus", "C++"))
        if own:
            why.append("当前空间")
        boost = (
            (0.28 if r["picked"] else 0.16 if matched else 0)
            + (0.10 if tech else 0)
            + (0.06 if own else 0)
        )
        boost += 0.26 if alias else 0
        lex = bm + 4 * exact + 4 * alias
        evidence.append((idx, lex, sim if sim >= 0.5 else 0, int(tag), boost, why))
    scores = {
        i: boost + (0.12 if query and query in records[i]["title"].casefold() else 0)
        for i, _, _, _, boost, _ in evidence
    }
    # Weighted reciprocal rank fusion. Equal evidence receives the same rank.
    for col, weight in [(1, 1), (2, 1), (3, 0.32)]:
        previous = None
        for pos, row in enumerate(sorted(evidence, key=lambda x: -x[col])):
            if not row[col]:
                break
            if previous != row[col]:
                rank_pos = pos
            scores[row[0]] += weight * 8 / (8 + rank_pos)
            previous = row[col]
    hits = []
    for i, *_, reasons in sorted(evidence, key=lambda x: -scores[x[0]]):
        r = records[i]
        hits.append(
            dict(
                id=r["id"],
                resource_id=r["resource_id"],
                release_id=r["release_id"],
                resource_type=r["resource_type"],
                source=r["source"],
                kind=r["kind"],
                title=r["title"],
                owner=r["owner"],
                version=r.get("version"),
                description=r["description"][:220],
                route=r["route"],
                action=r["action"],
                reasons=reasons,
            )
        )
    return hits, mode


@router.post("/search")
def search(body: Query, user=User):
    context, records = snapshot(user, body)
    hits, mode = rank(context, records, body)
    if mode == "hybrid":
        # Re-check after potentially slow inference without holding a SQLite read lock.
        current, fresh = snapshot(user, body)
        if current != context or fresh != records:
            return dict(hits=[], mode="changed", total=0)
    return dict(hits=hits[: body.limit], mode=mode, total=len(hits))
