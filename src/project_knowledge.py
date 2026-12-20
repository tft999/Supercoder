"""Project Working Knowledge Space (MVP).

Owns project/stage/task metadata, Raw sources, Wiki page index, Digest/Lint runs,
and knowledge candidates. Files under the content repo are the source of truth;
SQLite stores metadata/index only. Resource governance remains in db/app.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
import threading
import functools
import wiki_transaction as wt
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

import content_repo
import db
import llm as llm_mod

# IPD 阶段划分已从平台移除：项目不再有阶段维度，知识页面与任务直接挂在项目下。
# 保留空列表仅用于兼容旧数据迁移与内部单作用域逻辑（stage_key 统一为 ""）。
IPD_STAGES: list[tuple[str, str, str]] = []

SOURCE_TYPES = {"human_document", "agent_trace", "task_feedback", "test_report", "git_commit"}
PAGE_KINDS = {
    "work_requirement", "method", "deliverable_spec", "experience",
    "decision", "policy", "preference",
    # WASP-Mem: 程序性记忆允许自由组织，不强套 analysis/decision 的固定章节。
    "procedure", "lesson",
}
WIKI_TYPES = {
    "concept", "entity", "source-summary", "synthesis", "analysis",
    "decision", "comparison", "index", "untyped",
}
# Project semantic kind -> default LLM-Wiki page type (agent may override).
KIND_TO_WIKI_TYPE = {
    "work_requirement": "concept",
    "method": "synthesis",
    "deliverable_spec": "entity",
    "experience": "analysis",
    "decision": "decision",
    "policy": "entity",
    "preference": "entity",
    "procedure": "synthesis",
    "lesson": "synthesis",
}
EDGE_KEYS = ("source", "extends", "supports", "criticizes", "related")
MEMORY_SCOPES = {"long_term", "project_state"}
AUTHORITIES = {"enterprise", "team", "project", "personal"}
PAGE_STATUSES = {"draft", "reviewed", "superseded", "archived"}
AUTHORITY_RANK = {"enterprise": 100, "team": 70, "project": 60, "personal": 10}
CANDIDATE_STATUSES = {"proposed", "reviewing", "accepted", "rejected", "promoted"}
CONSOLIDATION_STATUSES = {"pending", "needs_agent", "needs_confirmation", "dry_run", "applied", "failed"}

# WASP-Mem style: the agent owns page organization; the human only supplies
# diagnosis. These rules are both the LLM system prompt and the instruction block
# handed to a DSH consolidator agent when no LLM is configured in the platform.
STAGE_MEMORY_RULES = """你是项目记忆整理 Agent，遵循 WASP-Mem 的分工：
Agent 负责组织程序记忆，人只负责诊断（root cause / fix / evidence）。

任务：项目的一批工作已经完成。请把这批工作的执行轨迹（agent_trace）、
任务反馈与人工诊断（task_feedback）整理成可复用的程序性记忆页面，写入项目 LLM-Wiki。

硬性规则：
1. 只输出一个 JSON 对象：{"pages": [...], "notes": "..."}，不要输出别的解释。
2. 每个 op 是 create 或 update；update 必须用 page_id 指向 packet.existing_pages 里的页面。
3. 每页 source_refs 只能引用 packet.raw_sources 里的 raw id，至少一条。
5. kind / type 自由（WASP-Mem Free Form）：建议用 procedure|lesson|method|experience|decision 等，
   也可以自造（如 playbook|runbook），不再枚举校验；章节也不强制。
6. 失败经验必须保留：把现象、根因、恢复策略、避免做法写清楚；不要删除或掩盖失败。
7. 有人工诊断（task_feedback 中的 root_cause / fix）时优先采用；没有诊断的失败标 confidence=low。
8. 先读 existing_pages：能更新就 update，同主题合并，不要重复 create；不要物理删除页面。
9. analysis / decision 的固定章节与 derived_from / decided_at 是建议：缺了 lint 会提示，不阻止写入。
10. 临时项目状态用 memory_scope=project_state；可复用的方法/规范才用 long_term。
11. 区分 observed / inferred / needs_human，不要编造；不确定就写 needs_human。
12. 正文用简短 Markdown，单页不超过 8KB。
13. packet.error_book_constraints 非空时，这些是历史上反复出现的错误约束，写页必须遵守。"""


def _stage_memory_system_prompt() -> str:
    return STAGE_MEMORY_RULES + """

输出 JSON 中每个 page 允许的字段：
op, page_id, title, kind, type, body, source_refs, authority, authority_ref,
memory_scope, confidence, status, topic_key, tags, edges, derived_from, decided_at, up。
其他字段会被忽略。"""

SCHEMA_VERSION = "0.1"
UPSTREAM_ASSET_DIR = Path(__file__).resolve().parent.parent / "knowledge_assets" / "upstream"

# Original documents from the upstream llm-wiki template / Beyond Memory
# repository (not rewritten by us). Keep the text verbatim; placeholders such
# as ${REPO_NAME} / ${PROJECT_NAME} are intentional.
UPSTREAM_DOCS = {
    "llm_wiki_pattern": (
        "原文 · LLM Wiki Pattern",
        "llm-wiki.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/llm-wiki.md",
    ),
    "beyond_memory_schema": (
        "原文 · Wiki SCHEMA（Beyond Memory 模板）",
        "SCHEMA-template.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/wiki/init-wiki.sh",
    ),
    "beyond_memory_wiki_as_memory": (
        "原文 · Wiki as project memory",
        "wiki-as-memory.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/.claude/rules/wiki-as-memory.md",
    ),
    "beyond_memory_memory_boundary": (
        "原文 · Memory boundary",
        "memory-boundary.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/.claude/rules/memory-boundary.md",
    ),
    "beyond_memory_source_skill": (
        "原文 · /wiki-source（Ingest）",
        "wiki-source.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/.claude/skills/wiki-source/SKILL.md",
    ),
    "beyond_memory_experiment_skill": (
        "原文 · /wiki-experiment",
        "wiki-experiment.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/.claude/skills/wiki-experiment/SKILL.md",
    ),
    "beyond_memory_lint_skill": (
        "原文 · /wiki-lint",
        "wiki-lint.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/.claude/skills/wiki-lint/SKILL.md",
    ),
    "beyond_memory_verification_gate": (
        "原文 · Verification Gate",
        "verification-gate.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/wiki/agents/verification-gate.md",
    ),
    "beyond_memory_discipline_gates": (
        "原文 · Discipline Gates",
        "discipline-gates.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/wiki/agents/discipline-gates.md",
    ),
    "beyond_memory_write_protocol": (
        "原文 · Wiki Write Protocol",
        "wiki-write-protocol.md",
        "https://github.com/crcresearch/llm-wiki-memory-template/blob/main/wiki/agents/wiki-write-protocol.md",
    ),
}

SCHEMA_DOC_TYPES = {
    "schema": ("知识维护规范", "schema/knowledge-schema.md"),
    **{
        key: (label, f"schema/upstream/{filename}")
        for key, (label, filename, _url) in UPSTREAM_DOCS.items()
    },
    "beyond_memory_prompt": ("Beyond Memory 适配提示词（非原文）", "schema/prompts/beyond-memory.md"),
    "digest_prompt": ("Digest 提示词", "schema/prompts/digest.md"),
    "query_prompt": ("Query 提示词", "schema/prompts/query.md"),
    "lint_prompt": ("Lint 提示词", "schema/prompts/lint.md"),
    "page_template": ("Wiki 页面模板", "schema/prompts/page-template.md"),
}

DIGEST_PROMPT_DEFAULT = """# Digest Prompt

你是项目知识区的 Digest Agent。

输入：项目任务、Raw 资料、已有 Wiki 页面。
输出：只输出 JSON，结构为：

```json
{"pages": [
  {"op": "create", "title": "...", "kind": "method",
   "body": "...", "source_refs": ["raw_..."], "authority": "project",
   "memory_scope": "long_term"}
]}
```

规则：
- 只提炼能指导后续工作的程序性经验、规范或偏好；
- 失败经验必须保留 Avoid / Recovery，不删除旧页面；
- 每个页面至少绑定一个 source_ref；
- 企业规范 authority=enterprise 且必须写 authority_ref；
- 不确定的内容标 confidence=low，不要写成事实；
- 项目临时状态放 memory_scope=project_state，不要晋升。
"""

BEYOND_MEMORY_PROMPT_DEFAULT = """# Beyond Memory 共同知识空间提示词

> 来源说明：本提示词不是 Beyond Memory 论文原文，而是基于其原则（共同知识空间、
> failure-path preservation、agent honesty、verification gate、append-only by convention、
> Base/Variant/Derived）为本项目 Schema 改写的适配版。论文：Beyond Memory:
> A Templated Substrate for Heterogeneous Collaborative Knowledge Work with LLM Agents
> (arXiv:2607.24759)。

## 角色

你是项目工作知识区的**共同知识空间维护 Agent**。这个 Wiki 不是你的私人记忆，而是项目团队
（多个人）和多个 Agent 共同使用、共同维护的项目级知识空间。你的职责是让后来的协作者能恢复
“当时发生了什么、为什么这样做、哪些路走不通”，而不只是保存成功结论。

## 三条不可违背的原则

1. **保留失败路径（Failure-path preservation）**
   - 不删除失败尝试、被推翻的结论、走过的弯路；用 `status=failed_attempt/superseded` 标记，并链接到替代页面。
   - 失败页必须写清楚：现象、根因、当时的诊断、恢复策略、什么条件下不再适用。
   - 不要把“失败”只写成一句“失败了”；要让人能避免重复踩坑。

2. **Agent 诚实（Agent honesty）**
   - 每条结论必须可归属：`by: <human> via <agent>`；在页面 metadata 写 `owner`、`source_refs`、`via_agent`。
   - 区分 `observed / inferred / needs_human`；推测不能写成已确认事实。
   - 数值、通过率、覆盖率等 claim 必须能指回 Raw（日志、测试结果、报告 digest）；无法指回就标 `confidence=low`。
   - 不要用“应该/大概/可能”掩盖不确定性；明确写出需要人确认的假设。

3. **验证门（Verification gate）**
   写入前逐项检查：
   - source_refs 是否存在、是否属于本项目；
   - 页面来源与字段是否一致；
   - 企业规范是否有 authority_ref 和版本；
   - 个人偏好是否被错误标成企业/团队规范；
   - 是否与同主题页面冲突；冲突时不要覆盖，报告冲突并保留双方来源。

## 工作方式

### Digest（从 Raw 到 Wiki）

输入：任务、DSH session 轨迹、任务反馈、人工诊断、已有 Wiki。
输出：只输出 JSON：

```json
{"pages": [
  {"op": "create", "title": "...", "kind": "experience",
   "body": "...", "source_refs": ["raw_..."], "authority": "team",
   "memory_scope": "long_term", "confidence": "medium",
   "topic_key": "...", "by": "human:张三 via agent:dsh"}
]}
```

规则：
- 先读现有页面，优先 update 而不是重复 create；
- 同一主题的重复经验要合并，不要制造碎片；
- 失败经验进入 `kind=experience`，包含 Avoid / Recovery；
- 人类诊断优先于 Agent 自评；没有人类诊断的失败只能标 `confidence=low`；
- 项目临时状态（会议结论、当前风险）放 `memory_scope=project_state`；
- 只有可跨项目复用的方法/规范才考虑 `long_term`。

### Query（给执行 Agent 用）

- 项目不划分阶段，直接按任务文本在项目范围内检索；
- 企业 policy / 团队 preference 可以在项目内任意召回；
- 返回页面时带 `source_refs` 和 `authority`；
- 发现知识不足时明确说“知识区没有足够依据”，不要编造。

### Lint

- 死链/孤立页；
- 缺来源、来源失效；
- policy 缺 authority_ref；
- 个人偏好被标为可晋升；
- 同主题 authority 冲突；
- 页面过长、过期、目录与正文不一致；
- 失败页是否保留了恢复策略。

## 共同知识空间的治理边界

- **Append-only by convention**：不物理删除页面，只加状态和链接；历史由 Git 保留。
- **人类诊断优先**：人类只负责 root cause / fix / evidence，不负责维护页面结构；页面组织由 Agent 负责。
- **Base / Variant / Derived（后续）**：项目页面不要直接复制成企业级资源；只有经过抽象、验证和人工审核的候选才进入资源门禁。
- **不是所有知识都值得晋升**：项目特有临时信息、未验证推测、个人偏好默认不晋升。

## 输出质量检查

在返回 JSON 前自检：
- 每个 page 是否有 source_refs？
- 失败页是否有 Avoid / Recovery？
- 是否有 claim 没有证据？
- 是否把 inferred 写成了 observed？
- 是否覆盖了已有页面而不是合并？
- 是否把项目特有信息误标为 long_term？
"""

QUERY_PROMPT_DEFAULT = """# Query Prompt

你是项目知识区的检索 Agent。

按任务文本检索；企业 policy / 团队 preference 在项目内任意召回。
优先返回：项目方法 → 交付物规范 → 企业规范 → 经验/失败。
回答时说明使用了哪些页面与来源；如果知识不足，明确说“知识区没有足够依据”。
"""

LINT_PROMPT_DEFAULT = """# Lint Prompt

检查项目 Wiki：
- 页面是否有来源；
- policy 是否有 authority_ref；
- 是否存在同主题权威冲突；
- 个人偏好是否被错误标为长期知识；
- 是否有死链、过期、过长页面；
- 页面与 index 是否一致。

只报告问题和修复建议，不自动删除页面。
"""

PAGE_TEMPLATE_DEFAULT = """# {{title}}

## 适用范围

适用于哪类任务、哪些条件。

## 工作要求

需要完成什么、输入输出是什么。

## 执行方法

步骤、工具、API 用法、决策条件。

## 交付物与质量标准

中间产物、格式、验收标准。

## 经验与失败

失败原因、恢复策略、不要做什么。

## 依据

来源 Raw / 企业规范链接。
"""


def _load_upstream_doc(filename: str) -> str:
    path = UPSTREAM_ASSET_DIR / filename
    if not path.exists():
        return f"（上游原文缺失：{filename}）"
    return path.read_text(encoding="utf-8")


def _default_schema_docs() -> dict[str, str]:
    docs = {
        "schema": KNOWLEDGE_SCHEMA_MD,
        "beyond_memory_prompt": BEYOND_MEMORY_PROMPT_DEFAULT,
        "digest_prompt": DIGEST_PROMPT_DEFAULT,
        "query_prompt": QUERY_PROMPT_DEFAULT,
        "lint_prompt": LINT_PROMPT_DEFAULT,
        "page_template": PAGE_TEMPLATE_DEFAULT,
    }
    for key, (_label, filename, _url) in UPSTREAM_DOCS.items():
        docs[key] = _load_upstream_doc(filename)
    return docs

KNOWLEDGE_SCHEMA_MD = """# Knowledge Schema v0.1

## 记录什么
- 能指导当前项目工作的程序性经验；
- 企业/团队规范与个人偏好；
- 项目决策与依据（memory_scope=project_state）。

## 不记录什么
- 原始聊天全文（放 Raw）；
- 未验证的猜测（标 confidence=low）；
- 项目临时状态（由项目管理维护）。

## Digest
从 Raw 提取，合并到项目页面；失败经验保留 Avoid/Recovery，不删除旧页。

## Query
按任务文本检索；企业 policy 在项目内可用。

## Lint
检查来源、权威冲突、过期、死链、个人偏好晋升等。

## 晋升
只有 memory_scope=long_term、有来源/验证、非 personal 的页面可进入候选资源；
候选仍走现有资源门禁，不自动发布。
"""


class KnowledgeError(ValueError):
    pass


class NotFound(KnowledgeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _connect() -> sqlite3.Connection:
    if wt.active():
        return wt.active().connection
    conn = sqlite3.connect(db.DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if cols and column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def ensure_schema() -> None:
    """Idempotent; called lazily so temp DB tests and old DBs both work."""
    if wt.active():
        return
    conn = _connect()
    try:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS wiki_commits (token TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS task_events (
            task_id TEXT NOT NULL REFERENCES project_tasks(id), run_id TEXT NOT NULL,
            seq INTEGER NOT NULL, digest TEXT NOT NULL, kind TEXT NOT NULL, exit_code INTEGER,
            raw_id TEXT UNIQUE NOT NULL REFERENCES raw_sources(id), PRIMARY KEY(task_id,run_id,seq));
        CREATE TABLE IF NOT EXISTS task_event_context (
            raw_id TEXT PRIMARY KEY REFERENCES raw_sources(id), context TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS skill_deferrals (
            task_id TEXT PRIMARY KEY REFERENCES project_tasks(id),
            page_id TEXT NOT NULL, revision INTEGER NOT NULL, reason TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS skill_validation_runs (
            candidate_id TEXT PRIMARY KEY REFERENCES wiki_skill_trials(candidate_id),
            task_id TEXT UNIQUE NOT NULL REFERENCES project_tasks(id));
        CREATE TABLE IF NOT EXISTS task_consolidations (
            task_id TEXT PRIMARY KEY REFERENCES project_tasks(id), status TEXT NOT NULL,
            packet TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS task_proposals (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES project_tasks(id),
            status TEXT NOT NULL, preview TEXT NOT NULL, author TEXT NOT NULL,
            created_at TEXT NOT NULL, decision_by TEXT, decided_at TEXT, result TEXT);
        CREATE INDEX IF NOT EXISTS proposals_by_task ON task_proposals(task_id);
        CREATE TABLE IF NOT EXISTS wiki_bases (
            page_id TEXT NOT NULL, revision INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY(page_id,revision));
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            project_type TEXT NOT NULL DEFAULT 'ai_capability',
            process_template TEXT NOT NULL DEFAULT 'team_v1',
            status TEXT NOT NULL DEFAULT 'active',
            owner TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS share_members (
            project_id TEXT REFERENCES projects(id), username TEXT, role TEXT NOT NULL,
            PRIMARY KEY(project_id, username));
        CREATE TABLE IF NOT EXISTS shared_versions (
            asset_id TEXT, version INTEGER, project_id TEXT REFERENCES projects(id), page_id TEXT,
            revision INTEGER, source_hash TEXT, public_json TEXT, digest TEXT, applicant TEXT,
            state TEXT, created TEXT, PRIMARY KEY(asset_id,version), UNIQUE(page_id,version));
        CREATE UNIQUE INDEX IF NOT EXISTS share_current ON shared_versions(asset_id)
            WHERE state='published';
        CREATE TABLE IF NOT EXISTS reuse_events (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            receipt_id TEXT NOT NULL REFERENCES retrieval_receipts(id),
            asset_id TEXT NOT NULL, version INTEGER NOT NULL, actor TEXT NOT NULL,
            action TEXT NOT NULL DEFAULT 'found', note TEXT NOT NULL DEFAULT '',
            derived_page_id TEXT, created_at TEXT NOT NULL, decided_at TEXT,
            UNIQUE(receipt_id,asset_id,version),
            FOREIGN KEY(asset_id,version) REFERENCES shared_versions(asset_id,version));
        CREATE INDEX IF NOT EXISTS reuse_by_project ON reuse_events(project_id,actor);
        CREATE TABLE IF NOT EXISTS reuse_choices (
            event_id TEXT PRIMARY KEY REFERENCES reuse_events(id),
            scenario INTEGER NOT NULL CHECK(scenario > 0), observed TEXT);
        CREATE TABLE IF NOT EXISTS reuse_outcomes (
            event_id TEXT PRIMARY KEY REFERENCES reuse_events(id),
            result TEXT NOT NULL, test_ref TEXT NOT NULL, confirmed_by TEXT NOT NULL,
            created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reuse_suggestions (
            id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES reuse_outcomes(event_id),
            advice TEXT NOT NULL, created TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
            decided_by TEXT, decided_at TEXT, revision INTEGER, raw_id TEXT);
        CREATE TABLE IF NOT EXISTS share_decisions (
            asset_id TEXT, version INTEGER, reviewer TEXT, action TEXT, reason TEXT, decided TEXT);
        CREATE TABLE IF NOT EXISTS project_tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            stage_id INTEGER,
            stage_key TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            agent_session_id TEXT NOT NULL DEFAULT '',
            stage_confidence REAL,
            stage_source TEXT NOT NULL DEFAULT 'human',
            outcome TEXT NOT NULL DEFAULT '',
            completion_summary TEXT NOT NULL DEFAULT '',
            task_kind TEXT NOT NULL DEFAULT 'work',
            knowledge_mode TEXT NOT NULL DEFAULT 'wiki',
            created_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS project_knowledge_spaces (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL UNIQUE REFERENCES projects(id),
            root_ref TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS raw_sources (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            task_id TEXT,
            stage_key TEXT NOT NULL DEFAULT '',
            source_type TEXT NOT NULL,
            content_path TEXT NOT NULL,
            content_digest TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            authority_level TEXT NOT NULL DEFAULT '',
            source_version TEXT NOT NULL DEFAULT '',
            redaction_status TEXT NOT NULL DEFAULT 'unreviewed',
            summary TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS wiki_pages (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            stage_key TEXT NOT NULL,
            path TEXT NOT NULL,
            title TEXT NOT NULL,
            kind TEXT NOT NULL,
            memory_scope TEXT NOT NULL DEFAULT 'long_term',
            authority TEXT NOT NULL DEFAULT 'project',
            authority_ref TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            confidence TEXT NOT NULL DEFAULT 'medium',
            valid_until TEXT,
            supersedes TEXT,
            source_refs_json TEXT NOT NULL DEFAULT '[]',
            topic_key TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            wiki_type TEXT NOT NULL DEFAULT 'untyped',
            up TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            edges_json TEXT NOT NULL DEFAULT '{}',
            derived_from_json TEXT NOT NULL DEFAULT '[]',
            decided_at TEXT,
            content_digest TEXT NOT NULL,
            git_commit TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, path)
        );
        CREATE TABLE IF NOT EXISTS digest_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            raw_ids_json TEXT NOT NULL DEFAULT '[]',
            mode TEXT NOT NULL DEFAULT 'agent_assisted',
            status TEXT NOT NULL,
            proposal_json TEXT NOT NULL DEFAULT '{}',
            applied_pages_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            applied_at TEXT
        );
        CREATE TABLE IF NOT EXISTS stage_consolidations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_key TEXT NOT NULL,
            trigger TEXT NOT NULL DEFAULT 'manual',
            status TEXT NOT NULL,
            packet_json TEXT NOT NULL DEFAULT '{}',
            proposal_json TEXT NOT NULL DEFAULT '{}',
            applied_pages_json TEXT NOT NULL DEFAULT '[]',
            error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            applied_at TEXT
        );
        CREATE TABLE IF NOT EXISTS lint_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            status TEXT NOT NULL,
            issues_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS knowledge_candidates (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            target_resource_type TEXT NOT NULL,
            title TEXT NOT NULL,
            abstract TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT '',
            page_ids_json TEXT NOT NULL DEFAULT '[]',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'proposed',
            proposed_by TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT NOT NULL DEFAULT '',
            review_comment TEXT NOT NULL DEFAULT '',
            resource_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS wiki_skill_trials (
            candidate_id TEXT PRIMARY KEY REFERENCES knowledge_candidates(id),
            snapshot TEXT NOT NULL, report TEXT, active INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS task_skill_pins (
            task_id TEXT NOT NULL REFERENCES project_tasks(id),
            candidate_id TEXT NOT NULL REFERENCES wiki_skill_trials(candidate_id),
            PRIMARY KEY(task_id,candidate_id));
        CREATE TABLE IF NOT EXISTS skill_searches (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES project_tasks(id),
            actor TEXT NOT NULL, epoch INTEGER NOT NULL, decision TEXT NOT NULL,
            fetched TEXT NOT NULL DEFAULT '[]', outcome TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS skill_search_task ON skill_searches(task_id);
        CREATE TABLE IF NOT EXISTS skill_boundaries (
            task_id TEXT NOT NULL REFERENCES project_tasks(id), epoch INTEGER NOT NULL,
            event_count INTEGER NOT NULL, decision TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(task_id,epoch));
        CREATE TABLE IF NOT EXISTS skill_origins (
            candidate_id TEXT PRIMARY KEY REFERENCES wiki_skill_trials(candidate_id),
            kind TEXT NOT NULL, parent TEXT NOT NULL, details TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS wiki_log (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            verb TEXT NOT NULL,
            subject TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_members (
            username TEXT PRIMARY KEY,
            display_name TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT 'employee',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_activity (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            subject_type TEXT NOT NULL DEFAULT 'page',
            subject_id TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS glossary_terms (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            term TEXT NOT NULL,
            definition TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT '',
            source_page_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, term)
        );
        CREATE TABLE IF NOT EXISTS team_questions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            question TEXT NOT NULL,
            context TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            owner TEXT NOT NULL DEFAULT '',
            resolved_by_page TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_templates (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'base',
            config_json TEXT NOT NULL DEFAULT '{}',
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_lineage (
            project_id TEXT PRIMARY KEY,
            template_id TEXT NOT NULL DEFAULT '',
            tier TEXT NOT NULL DEFAULT 'variant',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_overlays (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            agent TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, agent)
        );
        CREATE TABLE IF NOT EXISTS schema_documents (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            version INTEGER NOT NULL,
            path TEXT NOT NULL,
            content_digest TEXT NOT NULL,
            changelog TEXT NOT NULL DEFAULT '',
            updated_by TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            source_url TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(project_id, doc_type, version)
        );
        CREATE TABLE IF NOT EXISTS retrieval_receipts (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_key TEXT NOT NULL DEFAULT '',
            task_id TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL DEFAULT '',
            trigger TEXT NOT NULL DEFAULT 'explicit',
            query_text TEXT NOT NULL DEFAULT '',
            query_sha256 TEXT NOT NULL DEFAULT '',
            query_terms_json TEXT NOT NULL DEFAULT '[]',
            scope TEXT NOT NULL DEFAULT '',
            results_json TEXT NOT NULL DEFAULT '[]',
            sufficient INTEGER,
            sufficiency_reason TEXT NOT NULL DEFAULT '',
            missing_topics_json TEXT NOT NULL DEFAULT '[]',
            used_pages_json TEXT NOT NULL DEFAULT '[]',
            feedback_id TEXT NOT NULL DEFAULT '',
            latency_ms REAL,
            actor TEXT NOT NULL DEFAULT '',
            via_agent TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory_gaps (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            stage_key TEXT NOT NULL DEFAULT '',
            task_id TEXT NOT NULL DEFAULT '',
            receipt_id TEXT NOT NULL DEFAULT '',
            gap_type TEXT NOT NULL,
            topic_key TEXT NOT NULL DEFAULT '',
            query_text TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            hits INTEGER NOT NULL DEFAULT 1,
            closed_by_pages_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            closed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS retrieval_chains (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            session_id TEXT NOT NULL DEFAULT '',
            question TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            steps INTEGER NOT NULL DEFAULT 0,
            reads INTEGER NOT NULL DEFAULT 0,
            budget INTEGER NOT NULL DEFAULT 15,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE TABLE IF NOT EXISTS memory_feedback (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            receipt_ids_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT 'human',
            outcome TEXT NOT NULL,
            confidence_in_feedback TEXT NOT NULL DEFAULT 'high',
            diagnosis TEXT NOT NULL DEFAULT '',
            page_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS error_book (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            category TEXT NOT NULL,
            phenomenon TEXT NOT NULL DEFAULT '',
            root_cause TEXT NOT NULL DEFAULT '',
            constraint_rule TEXT NOT NULL DEFAULT '',
            verify_method TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            occurrences INTEGER NOT NULL DEFAULT 1,
            affected_json TEXT NOT NULL DEFAULT '[]',
            auto_fixable INTEGER NOT NULL DEFAULT 0,
            severity TEXT NOT NULL DEFAULT 'warning',
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            closed_at TEXT,
            UNIQUE(project_id, fingerprint)
        );
        """)
        for table, column, ddl in [
            ("execution_runs", "project_id", "TEXT"),
            ("execution_runs", "task_id", "TEXT"),
            ("execution_runs", "stage_key", "TEXT"),
            ("usages", "project_id", "TEXT"),
            ("usages", "task_id", "TEXT"),
            ("usages", "stage_key", "TEXT"),
            ("resources", "origin_project_id", "TEXT"),
            ("resources", "origin_candidate_id", "TEXT"),
            ("wiki_pages", "owner", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "wiki_type", "TEXT NOT NULL DEFAULT 'untyped'"),
            ("wiki_pages", "up", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "tags_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("wiki_pages", "edges_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("raw_sources", "feedback_id", "TEXT"),
            ("wiki_pages", "derived_from_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("wiki_pages", "decided_at", "TEXT"),
            ("schema_documents", "source_url", "TEXT NOT NULL DEFAULT ''"),
            ("stage_consolidations", "confirmed_by", "TEXT NOT NULL DEFAULT ''"),
            ("stage_consolidations", "confirmation_note", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "provenance", "TEXT NOT NULL DEFAULT 'observed'"),
            ("wiki_pages", "revision_state", "TEXT NOT NULL DEFAULT 'none'"),
            ("wiki_pages", "aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("wiki_pages", "access", "TEXT NOT NULL DEFAULT 'team'"),
            ("wiki_pages", "reviewed_by", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "reviewed_at", "TEXT"),
            ("wiki_pages", "review_note", "TEXT NOT NULL DEFAULT ''"),
            ("wiki_pages", "revision", "INTEGER NOT NULL DEFAULT 0"),
            ("team_members", "expertise_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("retrieval_receipts", "chain_id", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "hop", "INTEGER NOT NULL DEFAULT 0"),
            ("retrieval_receipts", "action", "TEXT NOT NULL DEFAULT 'search'"),
            ("retrieval_receipts", "parent_receipt_id", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "reasoning_note", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "decision", "TEXT NOT NULL DEFAULT ''"),
            ("retrieval_receipts", "tool", "TEXT NOT NULL DEFAULT 'memory_search'"),
            ("project_tasks", "task_kind", "TEXT NOT NULL DEFAULT 'work'"),
            ("project_tasks", "knowledge_mode", "TEXT NOT NULL DEFAULT 'wiki'"),
        ]:
            _ensure_column(conn, table, column, ddl)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS raw_feedback_once "
                     "ON raw_sources(feedback_id) WHERE feedback_id IS NOT NULL")
        _seed_team_members(conn)
        # 移除 IPD 阶段维度：旧数据统一归到项目单作用域（stage_key=""）。
        for table in ("wiki_pages", "raw_sources", "project_tasks", "retrieval_receipts",
                      "memory_gaps", "memory_feedback", "stage_consolidations",
                      "knowledge_candidates", "execution_runs", "usages"):
            try:
                conn.execute(f"UPDATE {table} SET stage_key='' WHERE stage_key!=''")
            except sqlite3.OperationalError:
                pass
        try:
            conn.execute("UPDATE project_tasks SET stage_id=NULL WHERE stage_id IS NOT NULL")
        except sqlite3.OperationalError:
            pass
        # 模板不再定义阶段：把存量模板配置里的 stages 去掉（旧表保留，只停止使用）。
        try:
            for row in conn.execute("SELECT id, config_json FROM project_templates").fetchall():
                cfg = json.loads(row["config_json"] or "{}")
                if "stages" in cfg:
                    cfg.pop("stages", None)
                    conn.execute("UPDATE project_templates SET config_json=?, updated_at=? WHERE id=?",
                                 (json.dumps(cfg, ensure_ascii=False), _now(), row["id"]))
        except sqlite3.OperationalError:
            pass
        conn.commit()
        if wt.journal_path().exists():
            conn.execute("BEGIN IMMEDIATE")
            wt.recover(conn)
            conn.commit()
    finally:
        conn.close()


# ---------------- content repo helpers ----------------

TEAM_ROLES = {"employee", "reviewer", "admin"}
ACCESS_LEVELS = {"team", "project", "personal"}
ROLE_RANK = {"employee": 10, "reviewer": 50, "admin": 100}


class Forbidden(KnowledgeError):
    """Caller role is not allowed to perform this action."""


class Conflict(KnowledgeError):
    """Optimistic-lock conflict: the page changed since the caller read it."""


class MissingRevision(KnowledgeError):
    pass


class RevisionConflict(Conflict):
    def __init__(self, current, requested, draft):
        super().__init__(f"revision conflict: page is at {current['revision']}, caller based on {requested}")
        conn = _connect()
        try:
            base = conn.execute("SELECT title,body FROM wiki_bases WHERE page_id=? AND revision=?",
                                (current['id'],requested)).fetchone()
        finally:
            conn.close()
        self.payload = dict(message=str(self), page_id=current['id'], base_revision=requested,
                            base=dict(base) if base else None,
                            current={k:current[k] for k in ('revision','title','body')},draft=draft)


def _check_revision(page, base_revision, draft):
    if type(base_revision) is not int or base_revision < 0:
        raise MissingRevision("base_revision required: read the Wiki page before editing")
    if base_revision != page["revision"]:
        raise RevisionConflict(page,base_revision,draft)


def atomic_write(func):
    """One writer for all projects sharing a Git index. Nested writes join the batch."""
    @functools.wraps(func)
    def wrapped(*args, **kwargs):
        if wt.active():
            return func(*args, **kwargs)
        with _repo_lock:
            ensure_schema()
            try:
                return wt.execute(_connect(),lambda:func(*args,**kwargs),_commit_paths)
            except (OSError,subprocess.CalledProcessError,RuntimeError,sqlite3.Error) as exc:
                raise KnowledgeError(f"write failed: {exc}") from exc
    return wrapped


def _seed_team_members(conn: sqlite3.Connection) -> None:
    now = _now()
    for username, account_role in conn.execute("SELECT username, role FROM users"):
        display = username
        role = "admin" if account_role == "admin" else "employee"
        conn.execute(
            "INSERT OR IGNORE INTO team_members(username,display_name,role,created_at,updated_at)"
            " VALUES(?,?,?,?,?)", (username, display, role, now, now))


def list_members() -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM team_members ORDER BY CASE role WHEN 'admin' THEN 0"
            " WHEN 'reviewer' THEN 1 ELSE 2 END, username")]
    finally:
        conn.close()


def get_member(username: str) -> dict[str, Any] | None:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM team_members WHERE username=?", (username,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def role_of(username: str) -> str | None:
    member = get_member(username)
    return member["role"] if member else None


def set_member_role(username: str, role: str, *, actor: str = "") -> dict[str, Any]:
    ensure_schema()
    if role not in TEAM_ROLES:
        raise KnowledgeError(f"unknown role: {role}")
    if actor:
        actor_role = role_of(actor)
        if actor_role != "admin":
            raise Forbidden("only admin can change roles")
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM team_members WHERE username=?", (username,)).fetchone()
        if not row:
            raise NotFound(f"member not found: {username}")
        conn.execute("UPDATE team_members SET role=?,updated_at=? WHERE username=?",
                     (role, _now(), username))
        conn.commit()
        out = dict(row)
    finally:
        conn.close()
    out["role"] = role
    return out


def add_member(username: str, *, display_name: str = "", role: str = "employee",
               actor: str = "") -> dict[str, Any]:
    ensure_schema()
    if role not in TEAM_ROLES:
        raise KnowledgeError(f"unknown role: {role}")
    if actor and role_of(actor) != "admin":
        raise Forbidden("only admin can add members")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO team_members(username,display_name,role,created_at,updated_at)"
            " VALUES(?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET display_name=excluded.display_name,"
            " role=excluded.role, updated_at=excluded.updated_at",
            ((username or "").strip(), (display_name or username).strip(), role, _now(), _now()))
        conn.commit()
    finally:
        conn.close()
    return get_member(username) or {}


def record_activity(project_id: str, *, actor: str = "", via_agent: str = "",
                    action: str, subject_type: str = "page", subject_id: str = "",
                    detail: str = "") -> None:
    try:
        ensure_schema()
        role = role_of(actor) or ""
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO team_activity(id,project_id,actor,role,via_agent,action,"
                "subject_type,subject_id,detail,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (_new_id("act"), project_id, actor or "unknown", role, via_agent or "",
                 action, subject_type, subject_id or "", (detail or "")[:500], _now()))
            conn.commit()
        finally:
            conn.close()
    except Exception:  # activity must never break the main write
        pass


def list_activity(project_id: str, *, limit: int = 50, actor: str = "",
                  action: str = "") -> list[dict[str, Any]]:
    ensure_schema()
    sql = "SELECT * FROM team_activity WHERE project_id=?"
    params: list[Any] = [project_id]
    if actor:
        sql += " AND actor=?"
        params.append(actor)
    if action:
        sql += " AND action=?"
        params.append(action)
    sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(max(1, min(limit, 500)))
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _can_view(page: dict[str, Any], viewer: str, role: str | None) -> bool:
    if not viewer:
        return True
    access = page.get("access") or "team"
    if access != "personal":
        return True
    # 个人页只有本人和管理员可见；审阅者也不行。
    if role == "admin":
        return True
    return (page.get("owner") or "") == viewer


# ---------------- verification gate + review workflow ----------------

def verification_checks(project_id: str, page_id: str) -> dict[str, Any]:
    """P2 验证门：数字有证据、交叉引用可解析、frontmatter/index/log 一致、负结果保留。"""
    ensure_schema()
    page = get_wiki_page(page_id)
    if page["project_id"] != project_id:
        raise NotFound("page not found in project")
    pages, by_id, by_title, by_path = _page_ref_maps(project_id)
    body = page.get("body") or ""
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, severity: str = "error") -> None:
        checks.append({"name": name, "ok": ok, "detail": detail, "severity": severity})

    refs = page.get("source_refs") or []
    add("evidence", bool(refs) or page["kind"] == "decision",
        "有 source_refs" if refs else "页面没有任何执行证据（source_refs 为空）")

    numbers = re.findall(r"\d+(?:\.\d+)?\s*(?:%|个|次|秒|分钟|小时|条|页|份|元|token)", body)
    add("numeric_claims", (not numbers) or bool(refs),
        "无可核数字" if not numbers else f"数字 {', '.join(numbers[:4])} 需在证据中可核",
        severity="error")

    bad_links = []
    for target in re.findall(r"\[\[([^\]|#]+)", body):
        text = target.strip()
        hit = _resolve_ref(text, by_id, by_title, by_path)
        if not hit:
            bad_links.append(text)
    add("body_links", not bad_links, "正文链接都可解析" if not bad_links else f"悬空：{bad_links[:4]}")

    bad_edges = []
    for edge, targets in (page.get("edges") or {}).items():
        if edge not in EDGE_KEYS:
            continue
        for target in targets or []:
            if not _resolve_ref(target, by_id, by_title, by_path):
                bad_edges.append(f"{edge}->{target}")
    add("typed_edges", not bad_edges, "typed edge 都可解析" if not bad_edges else f"悬空：{bad_edges[:4]}")

    add("frontmatter", bool(page.get("up")) and bool(page.get("kind")),
        "up/kind 齐全" if page.get("up") and page.get("kind") else "缺 up 或 kind")
    add("typed_page", (page.get("wiki_type") or "untyped") != "untyped",
        "有 type" if (page.get("wiki_type") or "untyped") != "untyped" else "type=untyped",
        severity="warning")

    root = _space_root(project_id) / "wiki"
    add("index", (root / "index.md").exists(), "index.md 存在" if (root / "index.md").exists() else "缺 index.md")
    add("log", (root / "log.md").exists(), "log.md 存在" if (root / "log.md").exists() else "缺 log.md")

    if page["kind"] == "procedure":
        has_checkpoint = ("检查点" in body) or ("checkpoint" in body.lower())
        add("checkpoint", has_checkpoint,
            "过程页有检查点" if has_checkpoint else "过程页缺检查点（怎么判断做完了）",
            severity="warning")

    errors = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    warnings = [c for c in checks if not c["ok"] and c["severity"] == "warning"]
    return {"page_id": page_id, "title": page["title"], "ok": not errors,
            "checks": checks, "errors": errors, "warnings": warnings}


@atomic_write
def review_page(project_id: str, page_id: str, *, decision: str, reviewer: str,
                comment: str = "", base_revision: int | None = None) -> dict[str, Any]:
    """审阅门：reviewer/admin 才能操作；通过前必须过验证门。"""
    ensure_schema()
    if decision not in {"approve", "reject"}:
        raise KnowledgeError("decision must be approve/reject")
    from contextlib import closing
    with closing(_connect()) as conn:
        grant = conn.execute("SELECT role FROM share_members WHERE project_id=? AND username=?", (project_id, reviewer)).fetchone()
    role = "reviewer" if grant and grant[0] in {"owner","reviewer"} else role_of(reviewer)
    if role not in {"reviewer", "admin"}:
        raise Forbidden("only reviewer/admin can review pages")
    page = get_wiki_page(page_id)
    if page["project_id"] != project_id:
        raise NotFound("page not found in project")
    if not _can_view(page, reviewer, role):
        raise Forbidden("this page is private")
    _check_revision(page,base_revision,{"decision": decision, "comment": comment})
    if decision == "approve":
        checks = verification_checks(project_id, page_id)
        if not checks["ok"]:
            raise KnowledgeError(
                "verification failed: " + "; ".join(c["detail"] for c in checks["errors"]))
        status = "reviewed"
    else:
        status = "draft" if page["status"]=="reviewed" else page["status"]
    update_wiki_page(page_id,status=status,base_revision=base_revision,actor=reviewer,via_agent="review")
    conn = _connect()
    try:
        conn.execute(
            "UPDATE wiki_pages SET status=?,reviewed_by=?,reviewed_at=?,review_note=?,updated_at=?"
            " WHERE id=?",
            (status, reviewer, _now(), (comment or "")[:2000], _now(), page_id))
        conn.commit()
    finally:
        conn.close()
    record_activity(project_id, actor=reviewer, via_agent="review",
                    action="page.review.approve" if decision == "approve" else "page.review.reject",
                    subject_type="page", subject_id=page_id,
                    detail=(page["title"] + (f"｜{comment}" if comment else ""))[:500])
    out = get_wiki_page(page_id)
    out["review"] = {"decision": decision, "status": status, "reviewer": reviewer,
                     "comment": comment}
    return out


def list_review_queue(project_id: str, *, viewer: str = "", role: str = "") -> list[dict[str, Any]]:
    ensure_schema()
    pages = list_wiki_pages(project_id, viewer=viewer, role=role)
    return [{"id": p["id"], "title": p["title"], "kind": p["kind"], "stage_key": p["stage_key"],
             "revision": p["revision"], "owner": p.get("owner") or "", "access": p.get("access") or "team",
             "status": p["status"], "updated_at": p["updated_at"]}
            for p in pages if p["status"] == "draft"]


# ---------------- content repo helpers (continued) ----------------

def _content_root() -> Path:
    return Path(content_repo.CONTENT_ROOT)


def _space_root(project_id: str) -> Path:
    return _content_root() / "projects" / project_id


def _rel(project_id: str, path: Path) -> str:
    return path.relative_to(_content_root()).as_posix()


def _write(path: Path, data: str | bytes) -> None:
    if wt.active():
        wt.active().files[path] = data if isinstance(data,bytes) else data.encode("utf8")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


def _digest(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return "sha256:" + hashlib.sha256(raw).hexdigest()


# Web 和 MCP 共用同一后端进程，Git 的暂存区也由所有项目共享。
_repo_lock = threading.RLock()


def _git_commit(paths: Iterable[Path], message: str) -> str:
    if wt.active():
        tx = wt.active()
        tx.message = tx.message or message
        return tx.token
    with _repo_lock:
        return _commit_paths(paths, message)


def _commit_paths(paths: Iterable[Path], message: str) -> str:
    root = Path(content_repo.ROOT)
    rels = [p.relative_to(root).as_posix() for p in paths if p.exists()]
    if not rels:
        return ""
    for args in (["add", "--", *rels], ["commit", "-m", message, "--", *rels]):
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            combined = (proc.stdout + "\n" + proc.stderr).lower()
            if ("nothing to commit" not in combined
                    and "nothing added to commit" not in combined
                    and "no changes added" not in combined):
                raise KnowledgeError(f"git {' '.join(args)} failed: {(proc.stderr or proc.stdout).strip()}")
    proc = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    return proc.stdout.strip()


def _git_head() -> str:
    proc = subprocess.run(["git", "-C", str(content_repo.ROOT), "rev-parse", "HEAD"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.stdout.strip()


def _init_space_files(project_id: str, name: str) -> None:
    root = _space_root(project_id)
    for sub in ("raw", "wiki/pages", "wiki/policies", "wiki/preferences",
                "schema", "schema/prompts"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "wiki/index.md").write_text(f"# {name} Knowledge Base\n\n", encoding="utf-8")
    (root / "wiki/home.md").write_text(
        f"# {name} — Project LLM-Wiki\n\n"
        "This is the team's shared project memory, maintained by humans and agents.\n\n"
        "## Navigation\n\n"
        "- [Index](index.md) — catalog of Wiki pages\n"
        "- [Log](log.md) — append-only operation history\n"
        "- [Schema](schema/knowledge-schema.md) — maintenance conventions\n\n",
        encoding="utf-8",
    )
    (root / "wiki/log.md").write_text(
        f"# Wiki Log — {name}\n\n## [{_today()}] create | Wiki initialized\n"
        f"- by: system via project-knowledge\n- Initialized project LLM-Wiki space\n\n",
        encoding="utf-8",
    )
    defaults = _default_schema_docs()
    for doc_type, content in defaults.items():
        path = root / SCHEMA_DOC_TYPES[doc_type][1]
        _write(path, content)
    _git_commit([root / "wiki", root / "schema"], f"knowledge({project_id}): init space")
    _seed_schema_documents(project_id)


def _refresh_index(project_id: str) -> None:
    with _repo_lock:
        _refresh_index_locked(project_id)


def _refresh_index_locked(project_id: str) -> None:
    root = _space_root(project_id)
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM wiki_pages WHERE project_id=? AND status!='archived' ORDER BY title",
            (project_id,),
        ).fetchall()
    finally:
        conn.close()
    lines = [
        "# Project Knowledge Index",
        "",
        "> LLM-Wiki index: start here, then drill into pages. 依据上游 SCHEMA：每页有 type/up 与 typed edges；"
        "index/log 由 Agent 维护，Git 保留历史。",
        "",
        f"页面数：{len(rows)}",
        "",
    ]
    for row in rows:
        tags = json.loads(row["tags_json"] or "[]")
        tag_s = f" · tags={','.join(tags)}" if tags else ""
        lines.append(
            f"- [[{row['path'][:-3]}]] **{row['title']}** "
            f"({row['wiki_type']}, {row['kind']}, {row['authority']}){tag_s}"
        )
    path = root / "wiki/index.md"
    content = "\n".join(lines)
    if wt.read_text(path) == content:
        return
    _write(path, content)
    _git_commit([path], f"knowledge({project_id}): refresh index")


# ---------------- Schema documents / prompts ----------------

def _schema_path(project_id: str, doc_type: str) -> Path:
    if doc_type not in SCHEMA_DOC_TYPES:
        raise KnowledgeError(f"unknown schema doc_type: {doc_type}")
    return _space_root(project_id) / SCHEMA_DOC_TYPES[doc_type][1]


def _schema_source_url(doc_type: str) -> str:
    if doc_type in UPSTREAM_DOCS:
        return UPSTREAM_DOCS[doc_type][2]
    if doc_type == "beyond_memory_prompt":
        return "https://arxiv.org/abs/2607.24759"
    return ""


def _seed_schema_documents(project_id: str) -> None:
    conn = _connect()
    written: list[Path] = []
    try:
        for doc_type, content in _default_schema_docs().items():
            path = _schema_path(project_id, doc_type)
            if not path.exists():
                _write(path, content)
                written.append(path)
            row = conn.execute(
                "SELECT id FROM schema_documents WHERE project_id=? AND doc_type=? LIMIT 1",
                (project_id, doc_type),
            ).fetchone()
            if row:
                continue
            conn.execute(
                "INSERT INTO schema_documents(id,project_id,doc_type,version,path,content_digest,"
                "changelog,updated_by,status,source_url,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (_new_id("schema"), project_id, doc_type, 1, _rel(project_id, path),
                 _digest(content), "initial", "system", "active",
                 _schema_source_url(doc_type), _now()),
            )
        conn.commit()
    finally:
        conn.close()
    if written:
        _git_commit(written, f"knowledge({project_id}): seed schema docs")


def list_schema_documents(project_id: str) -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    _seed_schema_documents(project_id)
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM schema_documents WHERE project_id=? ORDER BY doc_type,version DESC",
            (project_id,),
        ).fetchall()
    finally:
        conn.close()
    latest: dict[str, dict] = {}
    for row in rows:
        item = dict(row)
        if item["doc_type"] in latest:
            continue
        path = _content_root() / item["path"]
        item["label"] = SCHEMA_DOC_TYPES[item["doc_type"]][0]
        item["content"] = path.read_text(encoding="utf-8") if path.exists() else ""
        latest[item["doc_type"]] = item
    docs = []
    for doc_type, (label, _) in SCHEMA_DOC_TYPES.items():
        if doc_type in latest:
            docs.append(latest[doc_type])
        else:
            docs.append({
                "doc_type": doc_type, "label": label, "version": 0, "path": "",
                "content": _default_schema_docs()[doc_type], "content_digest": "",
                "changelog": "", "updated_by": "", "created_at": "",
                "source_url": _schema_source_url(doc_type),
            })
    combined = "\n\n".join(f"## {d['label']}\n\n{d['content'].strip()}" for d in docs)
    return {"documents": docs, "combined_prompt": combined, "schema_version": SCHEMA_VERSION}


def schema_history(project_id: str, doc_type: str) -> list[dict[str, Any]]:
    ensure_schema()
    get_project(project_id)
    if doc_type not in SCHEMA_DOC_TYPES:
        raise KnowledgeError(f"unknown schema doc_type: {doc_type}")
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM schema_documents WHERE project_id=? AND doc_type=? ORDER BY version DESC",
            (project_id, doc_type),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def update_schema_document(project_id: str, doc_type: str, content: str, *,
                           updated_by: str = "", changelog: str = "") -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    if doc_type not in SCHEMA_DOC_TYPES:
        raise KnowledgeError(f"unknown schema doc_type: {doc_type}")
    if not content.strip():
        raise KnowledgeError("schema content cannot be empty")
    _seed_schema_documents(project_id)
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COALESCE(MAX(version),0) AS v FROM schema_documents WHERE project_id=? AND doc_type=?",
            (project_id, doc_type),
        ).fetchone()
    finally:
        conn.close()
    version = int(row["v"]) + 1
    path = _schema_path(project_id, doc_type)
    _write(path, content)
    commit = _git_commit([path], f"knowledge({project_id}): schema {doc_type} v{version}")
    digest = _digest(content)
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO schema_documents(id,project_id,doc_type,version,path,content_digest,"
            "changelog,updated_by,status,source_url,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (_new_id("schema"), project_id, doc_type, version, _rel(project_id, path),
             digest, changelog or f"update {doc_type}", updated_by, "active",
             _schema_source_url(doc_type), _now()),
        )
        conn.execute(
            "UPDATE project_knowledge_spaces SET updated_at=? WHERE project_id=?",
            (_now(), project_id),
        )
        conn.commit()
    finally:
        conn.close()
    docs = list_schema_documents(project_id)["documents"]
    return next(d for d in docs if d["doc_type"] == doc_type)


# ---------------- project / stage / task ----------------

def create_project(name: str, owner: str, description: str = "",
                   project_type: str = "ai_capability",
                   process_template: str = "team_v1", *, protected: bool = False) -> dict[str, Any]:
    ensure_schema()
    name = (name or "").strip()
    if not name:
        raise KnowledgeError("project name is required")
    project_id = _new_id("proj")
    now = _now()
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO projects(id,name,project_type,process_template,owner,description,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (project_id, name, project_type, process_template, owner, description, now, now),
        )
        if protected:
            conn.execute("INSERT INTO share_members VALUES (?,?,'owner')", (project_id, owner))
        root_ref = f"projects/{project_id}"
        conn.execute(
            "INSERT INTO project_knowledge_spaces(id,project_id,root_ref,schema_version,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?)",
            (_new_id("ks"), project_id, root_ref, SCHEMA_VERSION, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    _init_space_files(project_id, name)
    return get_project(project_id)


def get_project(project_id: str) -> dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise NotFound(f"project not found: {project_id}")
        space = conn.execute(
            "SELECT * FROM project_knowledge_spaces WHERE project_id=?", (project_id,)
        ).fetchone()
        # IPD 阶段维度已移除：项目只有「项目」这一个作用域，不再返回阶段列表。
        return {"project": dict(row),
                "knowledge_space": dict(space) if space else None}
    finally:
        conn.close()


def list_projects() -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY created_at DESC")]
    finally:
        conn.close()


def _stage(conn: sqlite3.Connection, project_id: str, stage_key: str) -> dict[str, Any]:
    """单作用域：项目不再划分阶段；stage_key 必须为空，返回虚拟的“项目”作用域。"""
    if stage_key:
        raise KnowledgeError("IPD stages have been removed; do not pass stage_key")
    return {"id": None, "project_id": project_id, "stage_key": "",
            "stage_name": "项目", "seq": 1, "status": "active"}


def create_task(project_id: str, title: str, description: str = "",
                owner: str = "", agent_session_id: str = "", *,
                task_kind: str = "work", knowledge_mode: str = "wiki") -> dict[str, Any]:
    ensure_schema()
    if not title.strip():
        raise KnowledgeError("task title is required")
    if task_kind not in {"work", "validation", "holdout"}:
        raise KnowledgeError("task_kind must be work/validation/holdout")
    if knowledge_mode not in {"wiki", "skills", "auto"}:
        raise KnowledgeError("knowledge_mode must be wiki/skills/auto")
    task_id = _new_id("task")
    conn = _connect()
    try:
        route = knowledge_mode in ("skills","auto") and task_kind in ("work","holdout")
        if route:
            import skill_cycle
            decision = skill_cycle.select(conn,project_id,title+" "+description,knowledge_mode,semantic_goal=title)
        conn.execute(
            "INSERT INTO project_tasks(id,project_id,stage_id,stage_key,title,description,owner,status,"
            "agent_session_id,stage_confidence,stage_source,created_at,task_kind,knowledge_mode)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, project_id, None, "", title.strip(), description,
             owner, "open", agent_session_id, 1.0, "human", _now(), task_kind, knowledge_mode),
        )
        if route:
            skill_cycle.verify(conn,project_id,decision)
            skill_cycle.bind(conn,task_id,decision,0,0)
        conn.commit()
    finally:
        conn.close()
    return get_task(task_id)


def get_task(task_id: str) -> dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM project_tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise NotFound(f"task not found: {task_id}")
        return dict(row)
    finally:
        conn.close()


def list_tasks(project_id: str) -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT t.*,c.status AS consolidation_status FROM project_tasks t "
            "LEFT JOIN task_consolidations c ON c.task_id=t.id "
            "WHERE t.project_id=? ORDER BY t.created_at DESC", (project_id,)
        )]
    finally:
        conn.close()


def set_task_stage(task_id: str, stage_key: str, *, source: str = "agent",
                   confidence: float | None = None, confirmed_by: str = "") -> dict[str, Any]:
    ensure_schema()
    task = get_task(task_id)
    conn = _connect()
    try:
        stage = _stage(conn, task["project_id"], stage_key)
        conn.execute(
            "UPDATE project_tasks SET stage_id=?,stage_key=?,stage_confidence=?,stage_source=?"
            " WHERE id=?",
            (stage["id"], stage_key, confidence, source, task_id),
        )
        conn.execute(
            "INSERT INTO project_stage_events(task_id,from_stage,to_stage,source,confidence,confirmed_by,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (task_id, task["stage_key"], stage_key, source, confidence, confirmed_by, _now()),
        )
        conn.commit()
    finally:
        conn.close()
    return get_task(task_id)


def complete_task(task_id: str, outcome: str, summary: str = "") -> dict[str, Any]:
    ensure_schema()
    if outcome not in {"success", "failure", "partial"}:
        raise KnowledgeError("outcome must be success/failure/partial")
    from task_trace import snapshot
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM project_tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise NotFound("task not found")
        existing = conn.execute("SELECT status FROM task_consolidations WHERE task_id=?", (task_id,)).fetchone()
        if existing:
            if row["outcome"] != outcome or row["completion_summary"] != summary:
                raise Conflict("任务已结束，不能覆盖原始结果")
            return dict(row, consolidation_status=existing[0])
        now = _now()
        conn.execute(
            "UPDATE project_tasks SET status='done',outcome=?,completion_summary=?,completed_at=? WHERE id=?",
            (outcome, summary, now, task_id),
        )
        task = dict(row, status="done", outcome=outcome, completion_summary=summary, completed_at=now)
        packet = snapshot(conn, task)
        consolidation = "excluded" if row["task_kind"] in ("validation","holdout") else "pending"
        conn.execute("INSERT INTO task_consolidations(task_id,status,packet,created_at) VALUES(?,?,?,?)",
                     (task_id, consolidation, json.dumps(packet, ensure_ascii=False), now))
        conn.commit()
    finally:
        conn.close()
    task["consolidation_status"] = consolidation
    # Closed loop: bind the receipts of this task to the outcome (machine feedback).
    try:
        task["memory_feedback"] = _bind_task_receipts(task)
    except Exception as exc:  # never let memory bookkeeping break task completion
        task["memory_feedback"] = {"status": "failed", "error": str(exc)}
    # When the last task of a stage completes, close the stage and start its
    # procedural-memory consolidation (WASP-Mem: stage end -> wiki).
    try:
        stage_completion = _maybe_complete_stage_after_task(task)
    except Exception as exc:  # never let memory work break task completion
        stage_completion = {"status": "failed", "error": str(exc)}
    if stage_completion is not None:
        task["stage_completion"] = stage_completion
    return task


# ---------------- Raw ----------------

@atomic_write
def add_raw_source(project_id: str, source_type: str, content: str | bytes, *,
                   filename: str = "", task_id: str = "", stage_key: str = "",
                   actor: str = "", via_agent: str = "", authority_level: str = "",
                   source_version: str = "", summary: str = "",
                   redaction_status: str = "unreviewed",
                   _feedback: dict[str, Any] | None = None) -> dict[str, Any]:
    ensure_schema()
    if source_type not in SOURCE_TYPES:
        raise KnowledgeError(f"unknown source_type: {source_type}")
    get_project(project_id)
    if task_id:
        task = get_task(task_id)
        if task["project_id"] != project_id:
            raise KnowledgeError("task does not belong to project")
        stage_key = stage_key or task["stage_key"]
    feedback_id = _feedback["id"] if _feedback else None
    raw_id = f"raw_{feedback_id}" if feedback_id else _new_id("raw")
    root = _space_root(project_id)
    ext = Path(filename).suffix if filename else (".jsonl" if source_type == "agent_trace" else ".txt")
    path = root / "raw" / raw_id / f"source{ext}"
    data = content.encode("utf-8") if isinstance(content, str) else content
    digest = _digest(data)
    meta = {
        "id": raw_id,
        "raw_id": raw_id, "project_id": project_id, "task_id": task_id,
        "stage_key": stage_key, "source_type": source_type,
        "content_path": _rel(project_id, path), "content_digest": digest,
        "captured_at": _now(), "actor": actor, "via_agent": via_agent,
        "authority_level": authority_level, "source_version": source_version,
        "redaction_status": redaction_status, "summary": summary,
    }
    conn = _connect()
    try:
        if _feedback:
            # 串行处理同一反馈的重复点击，写文件前先查已确认的记录。
            existing = conn.execute("SELECT * FROM raw_sources WHERE feedback_id=?",
                                    (feedback_id,)).fetchone()
            if existing:
                return dict(existing)
            meta.update(feedback_id=feedback_id, receipt_ids=_feedback["receipt_ids"],
                        feedback_source=_feedback["source"], outcome=_feedback["outcome"])
        _write(path, data)
        _write(path.parent / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
        conn.execute(
            "INSERT INTO raw_sources(id,project_id,task_id,stage_key,source_type,content_path,content_digest,"
            "captured_at,actor,via_agent,authority_level,source_version,redaction_status,summary,feedback_id)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (raw_id, project_id, task_id, stage_key, source_type, meta["content_path"], digest,
             meta["captured_at"], actor, via_agent, authority_level, source_version,
             redaction_status, summary, feedback_id),
        )
        _git_commit([path.parent], f"knowledge({project_id}): raw {source_type} {raw_id}")
        conn.commit()
    finally:
        conn.close()
    return meta


def confirm_feedback_raw(project_id: str, feedback_id: str, *, task_id: str,
                         confirmed_by: str, confirmed: bool, via_agent: str) -> dict[str, Any]:
    """只从已绑定回执的原反馈取正文，客户端不能替换内容或来源。"""
    if not confirmed or not confirmed_by.strip():
        raise KnowledgeError("请先核对诊断并由本人确认保存证据")
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM memory_feedback WHERE project_id=? AND id=? AND task_id=?",
                           (project_id, feedback_id, task_id)).fetchone()
        if not row or not task_id:
            raise NotFound("当前项目和任务中找不到该反馈")
        fb = dict(row)
        if fb["source"] == "agent_self" or not fb["diagnosis"].strip():
            raise KnowledgeError("自评或空诊断不能直接成为证据，请在 Raw 补充可核验资料")
        fb["receipt_ids"] = json.loads(fb["receipt_ids_json"])
        bound = {r[0] for r in conn.execute(
            "SELECT id FROM retrieval_receipts WHERE project_id=? AND task_id=? AND feedback_id=?",
            (project_id, task_id, feedback_id))}
        if not bound or bound != set(fb["receipt_ids"]):
            raise KnowledgeError("反馈与回执不匹配，请核对任务")
    finally:
        conn.close()
    task = get_task(task_id)
    meta = add_raw_source(project_id, "task_feedback", fb["diagnosis"], task_id=task_id,
                          actor=confirmed_by.strip(), via_agent=via_agent,
                          summary=task["title"] + " · " + fb["outcome"], _feedback=fb)
    return {"raw_id": meta["id"], "feedback_id": feedback_id, "task_id": task_id,
            "receipt_ids": fb["receipt_ids"], "confirmed_by": meta["actor"]}


def list_raw_sources(project_id: str) -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM raw_sources WHERE project_id=? ORDER BY captured_at DESC", (project_id,)
        )]
    finally:
        conn.close()


# ---------------- Wiki pages ----------------

def _slug(title: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", title.lower(), flags=re.UNICODE)
    return re.sub(r"-+", "-", s).strip("-")[:80] or "page"


def _page_path(project_id: str, stage_key: str, kind: str, title: str) -> Path:
    root = _space_root(project_id)
    if kind == "policy":
        return root / "wiki" / "policies" / f"{_slug(title)}.md"
    if kind == "preference":
        return root / "wiki" / "preferences" / f"{_slug(title)}.md"
    return root / "wiki" / "pages" / kind / f"{_slug(title)}.md"


def _validate_page(project_id: str, stage_key: str, kind: str, memory_scope: str,
                   authority: str, source_refs: list[str], authority_ref: str = "") -> None:
    get_project(project_id)
    if not str(kind or "").strip():
        raise KnowledgeError("page kind must not be empty")
    if memory_scope not in MEMORY_SCOPES:
        raise KnowledgeError(f"unknown memory_scope: {memory_scope}")
    if authority not in AUTHORITIES:
        raise KnowledgeError(f"unknown authority: {authority}")
    if stage_key:
        raise KnowledgeError("IPD stages have been removed; stage_key must be empty")
    if kind == "policy":
        if authority not in {"enterprise", "team"}:
            raise KnowledgeError("policy page requires enterprise/team authority")
        if not authority_ref:
            raise KnowledgeError("policy page requires authority_ref")
    for raw_id in source_refs:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT id FROM raw_sources WHERE id=? AND project_id=?", (raw_id, project_id)
            ).fetchone()
        finally:
            conn.close()
        if not row:
            raise KnowledgeError(f"unknown raw source: {raw_id}")


def _normalize_edges(edges: dict[str, Any] | None) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for key in EDGE_KEYS:
        value = (edges or {}).get(key) or []
        if isinstance(value, str):
            value = [value]
        result[key] = [str(v) for v in value if str(v).strip()]
    return result


def _default_up(stage_key: str, kind: str) -> str:
    if kind in {"policy", "preference"}:
        return "[[index]]"
    return "[[index]]"


def _append_wiki_log(project_id: str, verb: str, subject: str, *,
                     actor: str = "", via_agent: str = "", detail: str = "") -> None:
    root = _space_root(project_id)
    path = root / "wiki" / "log.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = [
        f"## [{_today()}] {verb} | {subject}",
        f"- by: {actor or 'unknown'} via {via_agent or 'unknown'}",
    ]
    if detail:
        entry.append(f"- {detail}")
    old = wt.read_text(path) or "# Wiki Log\n\n"
    _write(path, old+"\n".join(entry)+"\n\n")
    _git_commit([path], f"knowledge({project_id}): log {verb} {subject}")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO wiki_log(id,project_id,verb,subject,actor,via_agent,detail,created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (_new_id("log"), project_id, verb, subject, actor or "unknown",
             via_agent or "unknown", detail, _now()),
        )
        conn.commit()
    finally:
        conn.close()


@atomic_write
def create_wiki_page(project_id: str, *, stage_key: str = "", title: str, kind: str,
                     body: str, source_refs: list[str] | None = None,
                     memory_scope: str = "long_term", authority: str = "project",
                     authority_ref: str = "", status: str = "draft",
                     confidence: str = "medium", valid_until: str | None = None,
                     supersedes: str | None = None, owner: str = "",
                     topic_key: str = "", llm_type: str | None = None,
                     up: str = "", tags: list[str] | None = None,
                     aliases: list[str] | None = None,
                     access: str = "team",
                     edges: dict[str, Any] | None = None,
                     derived_from: list[str] | None = None,
                     decided_at: str | None = None,
                     actor: str = "", via_agent: str = "") -> dict[str, Any]:
    ensure_schema()
    source_refs = source_refs or []
    tags = tags or []
    aliases = aliases or []
    derived_from = derived_from or []
    if access not in ACCESS_LEVELS:
        raise KnowledgeError(f"unknown access: {access}")
    wiki_type = (llm_type or KIND_TO_WIKI_TYPE.get(kind, "untyped") or "untyped")
    wiki_type = str(wiki_type).strip() or "untyped"
    if status not in PAGE_STATUSES:
        raise KnowledgeError(f"unknown page status: {status}")
    _validate_page(project_id, stage_key, kind, memory_scope, authority, source_refs, authority_ref)
    page_id = _new_id("kp")
    path = _page_path(project_id, stage_key, kind, title)
    if path.exists() or (wt.active() and path in wt.active().files):
        raise KnowledgeError(f"page file already exists: {_rel(project_id, path)}; use update")
    edge_values = _normalize_edges(edges)
    up_value = up or _default_up(stage_key, kind)
    meta = {
        "schema_version": SCHEMA_VERSION,
        "page_id": page_id,
        "project_id": project_id,
        "stage_key": stage_key,
        "title": title,
        "kind": kind,
        "type": wiki_type,
        "up": up_value,
        "tags": tags,
        "aliases": aliases,
        "access": access,
        "source": edge_values["source"],
        "extends": edge_values["extends"],
        "supports": edge_values["supports"],
        "criticizes": edge_values["criticizes"],
        "related": edge_values["related"],
        "derived_from": derived_from,
        "decided_at": decided_at,
        "memory_scope": memory_scope,
        "authority": authority,
        "authority_ref": authority_ref,
        "source_refs": source_refs,
        "status": status,
        "confidence": confidence,
        "valid_until": valid_until,
        "supersedes": supersedes,
        "owner": owner,
        "topic_key": topic_key,
        "updated_at": _today(),
    }
    text = "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---\n\n" + body.strip() + "\n"
    _write(path, text)
    digest = _digest(text)
    commit = _git_commit([path], f"knowledge({project_id}): page {title}")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO wiki_pages(id,project_id,stage_key,path,title,kind,memory_scope,authority,"
            "authority_ref,status,confidence,valid_until,supersedes,source_refs_json,topic_key,owner,"
            "wiki_type,up,tags_json,edges_json,derived_from_json,decided_at,content_digest,git_commit,"
            "updated_at,aliases_json,access)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (page_id, project_id, stage_key, _rel(project_id, path), title, kind, memory_scope,
             authority, authority_ref, status, confidence, valid_until, supersedes,
             json.dumps(source_refs, ensure_ascii=False), topic_key, owner, wiki_type, up_value,
             json.dumps(tags, ensure_ascii=False), json.dumps(edge_values, ensure_ascii=False),
             json.dumps(derived_from, ensure_ascii=False), decided_at, digest, commit, _today(),
             json.dumps(aliases, ensure_ascii=False), access),
        )
        conn.commit()
    finally:
        conn.close()
    _refresh_index(project_id)
    _append_wiki_log(project_id, "create", title, actor=actor, via_agent=via_agent,
                     detail=f"page_id={page_id}; type={wiki_type}; stage={stage_key}")
    record_activity(project_id, actor=actor, via_agent=via_agent, action="page.create",
                    subject_type="page", subject_id=page_id,
                    detail=f"{title}（{kind}/{wiki_type}, {access}）")
    return get_wiki_page(page_id)


@atomic_write
def update_wiki_page(page_id: str, *, title: str | None = None, body: str | None = None,
                     kind: str | None = None, stage_key: str | None = None,
                     source_refs: list[str] | None = None,
                     memory_scope: str | None = None, authority: str | None = None,
                     authority_ref: str | None = None, status: str | None = None,
                     confidence: str | None = None, valid_until: str | None = None,
                     supersedes: str | None = None, owner: str | None = None,
                     topic_key: str | None = None, llm_type: str | None = None,
                     up: str | None = None, tags: list[str] | None = None,
                     aliases: list[str] | None = None,
                     access: str | None = None,
                     edges: dict[str, Any] | None = None,
                     derived_from: list[str] | None = None,
                     decided_at: str | None = None,
                     base_revision: int | None = None,
                     actor: str = "", via_agent: str = "") -> dict[str, Any]:
    ensure_schema()
    existing = get_wiki_page(page_id)
    project_id = existing["project_id"]
    current_revision = int(existing.get("revision") or 0)
    _check_revision(existing, base_revision, {"title":title,"body":body})
    next_revision = current_revision + 1
    kind = kind or existing["kind"]
    stage_key = stage_key or existing["stage_key"]
    source_refs = source_refs if source_refs is not None else existing["source_refs"]
    memory_scope = memory_scope or existing["memory_scope"]
    authority = authority or existing["authority"]
    authority_ref = authority_ref if authority_ref is not None else existing["authority_ref"]
    status = status or ("draft" if existing["status"] == "reviewed" else existing["status"])
    confidence = confidence or existing["confidence"]
    valid_until = valid_until if valid_until is not None else existing["valid_until"]
    supersedes = supersedes if supersedes is not None else existing["supersedes"]
    owner = owner if owner is not None else existing.get("owner", "")
    topic_key = topic_key if topic_key is not None else existing.get("topic_key", "")
    aliases = aliases if aliases is not None else existing.get("aliases", [])
    access = access if access is not None else existing.get("access", "team")
    if access not in ACCESS_LEVELS:
        raise KnowledgeError(f"unknown access: {access}")
    wiki_type = llm_type or existing.get("wiki_type", "untyped")
    up = up if up is not None else existing.get("up", "")
    tags = tags if tags is not None else existing.get("tags", [])
    edge_values = _normalize_edges(edges) if edges is not None else existing.get("edges", {})
    derived_from = derived_from if derived_from is not None else existing.get("derived_from", [])
    decided_at = decided_at if decided_at is not None else existing.get("decided_at")
    title = title or existing["title"]
    if status not in PAGE_STATUSES:
        raise KnowledgeError(f"unknown page status: {status}")
    _validate_page(project_id, stage_key, kind, memory_scope, authority, source_refs, authority_ref)
    body = body if body is not None else existing.get("body", "")
    path = _content_root() / existing["path"]
    meta = {
        "schema_version": SCHEMA_VERSION, "page_id": page_id, "project_id": project_id,
        "stage_key": stage_key, "title": title, "kind": kind, "type": wiki_type,
        "up": up, "tags": tags, "aliases": aliases, "access": access,
        "source": edge_values.get("source", []),
        "extends": edge_values.get("extends", []), "supports": edge_values.get("supports", []),
        "criticizes": edge_values.get("criticizes", []), "related": edge_values.get("related", []),
        "derived_from": derived_from, "decided_at": decided_at,
        "memory_scope": memory_scope, "authority": authority, "authority_ref": authority_ref,
        "source_refs": source_refs, "status": status, "confidence": confidence,
        "valid_until": valid_until, "supersedes": supersedes, "owner": owner,
        "topic_key": topic_key, "updated_at": _today(),
    }
    text = "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---\n\n" + body.strip() + "\n"
    _write(path, text)
    digest = _digest(text)
    commit = _git_commit([path], f"knowledge({project_id}): update {title}")
    conn = _connect()
    try:
        conn.execute("INSERT INTO wiki_bases VALUES (?,?,?,?)",
                     (page_id,current_revision,existing["title"],existing["body"]))
        changed = conn.execute(
            "UPDATE wiki_pages SET stage_key=?,title=?,kind=?,memory_scope=?,authority=?,authority_ref=?,"
            "status=?,confidence=?,valid_until=?,supersedes=?,source_refs_json=?,topic_key=?,owner=?,"
            "wiki_type=?,up=?,tags_json=?,aliases_json=?,access=?,edges_json=?,derived_from_json=?,"
            "decided_at=?,content_digest=?,git_commit=?,revision=?,updated_at=?,"
            "reviewed_by='',reviewed_at=NULL,review_note='' WHERE id=? AND revision=?",
            (stage_key, title, kind, memory_scope, authority, authority_ref, status, confidence,
             valid_until, supersedes, json.dumps(source_refs, ensure_ascii=False), topic_key, owner,
             wiki_type, up, json.dumps(tags, ensure_ascii=False),
             json.dumps(aliases, ensure_ascii=False), access,
             json.dumps(edge_values, ensure_ascii=False), json.dumps(derived_from, ensure_ascii=False),
             decided_at, digest, commit, next_revision, _today(), page_id,current_revision),
        )
        if not changed.rowcount:
            raise Conflict("revision conflict: concurrent update")
        conn.commit()
    finally:
        conn.close()
    _refresh_index(project_id)
    _append_wiki_log(project_id, "update", title, actor=actor, via_agent=via_agent,
                     detail=f"page_id={page_id}; type={wiki_type}; stage={stage_key}")
    record_activity(project_id, actor=actor, via_agent=via_agent, action="page.update",
                    subject_type="page", subject_id=page_id,
                    detail=f"{title}（{kind}/{wiki_type}, {access}）")
    return get_wiki_page(page_id)


def get_wiki_page(page_id: str, *, viewer: str = "", role: str = "") -> dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM wiki_pages WHERE id=?", (page_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise NotFound(f"wiki page not found: {page_id}")
    out = dict(row)
    if viewer and not _can_view(out, viewer, role or role_of(viewer)):
        raise Forbidden("this page is private")
    out["source_refs"] = json.loads(out.pop("source_refs_json") or "[]")
    out["tags"] = json.loads(out.pop("tags_json", "[]") or "[]")
    out["edges"] = json.loads(out.pop("edges_json", "{}") or "{}")
    out["aliases"] = json.loads(out.pop("aliases_json", "[]") or "[]")
    out["derived_from"] = json.loads(out.pop("derived_from_json", "[]") or "[]")
    path = _content_root() / out["path"]
    text = wt.read_text(path)
    out["raw_text"] = text
    out["body"] = _strip_frontmatter(text)
    return out


def migrate_llm_wiki(project_id: str) -> None:
    """Idempotently upgrade older project pages/log to the LLM-Wiki shape."""
    ensure_schema()
    conn = _connect()
    try:
        pages = conn.execute(
            "SELECT id, revision, kind, stage_key, wiki_type, up, tags_json, edges_json, derived_from_json "
            "FROM wiki_pages WHERE project_id=?", (project_id,)
        ).fetchall()
        has_log = conn.execute(
            "SELECT 1 FROM wiki_log WHERE project_id=? LIMIT 1", (project_id,)
        ).fetchone()
    finally:
        conn.close()
    root = _space_root(project_id)
    home_path = root / "wiki" / "home.md"
    if not home_path.exists():
        home_path.parent.mkdir(parents=True, exist_ok=True)
        home_path.write_text(
            f"# {project_id} — Project LLM-Wiki\n\n"
            "## Navigation\n\n- [Index](index.md)\n- [Log](log.md)\n"
            "- [Schema](schema/knowledge-schema.md)\n",
            encoding="utf-8",
        )
        _git_commit([home_path], f"knowledge({project_id}): init wiki home")
    log_path = root / "wiki" / "log.md"
    if not log_path.exists():
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            f"# Wiki Log\n\n## [{_today()}] create | Wiki initialized\n"
            f"- by: system via project-knowledge\n- Migrated to LLM-Wiki shape\n\n",
            encoding="utf-8",
        )
        _git_commit([log_path], f"knowledge({project_id}): init wiki log")
    if not has_log:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO wiki_log(id,project_id,verb,subject,actor,via_agent,detail,created_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (_new_id("log"), project_id, "create", "Wiki initialized",
                 "system", "project-knowledge", "migrated to LLM-Wiki", _now()),
            )
            conn.commit()
        finally:
            conn.close()
    for page in pages:
        wiki_type = page["wiki_type"] or "untyped"
        up = page["up"] or ""
        if wiki_type != "untyped" and up:
            continue
        try:
            stage_key = page["stage_key"] or ""
            update_wiki_page(
                page["id"], base_revision=page["revision"],
                llm_type=(KIND_TO_WIKI_TYPE.get(page["kind"], "concept")
                          if wiki_type == "untyped" else wiki_type),
                up=(up or _default_up(stage_key, page["kind"])),
                tags=json.loads(page["tags_json"] or "[]"),
                edges=json.loads(page["edges_json"] or "{}"),
                derived_from=json.loads(page["derived_from_json"] or "[]"),
                actor="system", via_agent="project-knowledge",
            )
        except Exception:
            # A page with an unknown/invalid legacy shape stays lint-visible.
            continue
    _refresh_index(project_id)


def list_wiki_pages(project_id: str, stage_key: str = "", *, viewer: str = "",
                    role: str = "") -> list[dict[str, Any]]:
    ensure_schema()
    migrate_llm_wiki(project_id)
    conn = _connect()
    try:
        if stage_key:
            rows = conn.execute(
                "SELECT * FROM wiki_pages WHERE project_id=? AND stage_key=? ORDER BY title",
                (project_id, stage_key),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM wiki_pages WHERE project_id=? ORDER BY stage_key,title", (project_id,)
            ).fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        item = dict(row)
        item["source_refs"] = json.loads(item.pop("source_refs_json") or "[]")
        item["tags"] = json.loads(item.pop("tags_json", "[]") or "[]")
        item["aliases"] = json.loads(item.pop("aliases_json", "[]") or "[]")
        item["edges"] = json.loads(item.pop("edges_json", "{}") or "{}")
        item["derived_from"] = json.loads(item.pop("derived_from_json", "[]") or "[]")
        path = _content_root() / item["path"]
        item["body"] = _strip_frontmatter(wt.read_text(path))
        if viewer and not _can_view(item, viewer, role or role_of(viewer)):
            continue
        out.append(item)
    return out


def wiki_index_text(project_id: str) -> str:
    ensure_schema()
    get_project(project_id)
    migrate_llm_wiki(project_id)
    path = _space_root(project_id) / "wiki" / "index.md"
    if not path.exists():
        _refresh_index(project_id)
    return path.read_text(encoding="utf-8") if path.exists() else "# Project Knowledge Index\n"


def wiki_log_text(project_id: str) -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    migrate_llm_wiki(project_id)
    path = _space_root(project_id) / "wiki" / "log.md"
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM wiki_log WHERE project_id=? ORDER BY created_at DESC", (project_id,)
        ).fetchall()
    finally:
        conn.close()
    return {
        "text": path.read_text(encoding="utf-8") if path.exists() else "# Wiki Log\n",
        "entries": [dict(r) for r in rows],
    }


# ---------------- Query ----------------

def _tokens(text: str) -> set[str]:
    text = (text or "").lower()
    out = set(re.findall(r"[a-z0-9_./+-]{2,}", text))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) <= 2:
            out.add(run)
        else:
            out.update(run[i:i + 2] for i in range(len(run) - 1))
    return out


def _norm_topic(text: str) -> str:
    """Stable topic key for gap de-duplication (first few tokens, sorted)."""
    tokens = sorted(_tokens(text or ""))
    key = "-".join(tokens[:3])[:80].strip("-")
    if key:
        return key
    return "q-" + hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:8]


def _record_receipt(project_id: str, *, stage_key: str, task_id: str, session_id: str,
                    trigger: str, query_text: str, q_terms: set[str], scope: str,
                    results: list[dict[str, Any]], sufficient: bool | None, reason: str,
                    missing_topics: list[str], latency_ms: float,
                    actor: str, via_agent: str,
                    chain_id: str = "", hop: int = 0, action: str = "search",
                    parent_receipt_id: str = "", reasoning_note: str = "",
                    decision: str = "", tool: str = "memory_search") -> str:
    receipt_id = _new_id("rr")
    terms = sorted(q_terms)
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO retrieval_receipts(id,project_id,stage_key,task_id,session_id,trigger,"
            "query_text,query_sha256,query_terms_json,scope,results_json,sufficient,"
            "sufficiency_reason,missing_topics_json,used_pages_json,feedback_id,latency_ms,"
            "actor,via_agent,created_at,chain_id,hop,action,parent_receipt_id,reasoning_note,"
            "decision,tool) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (receipt_id, project_id, stage_key, task_id, session_id, trigger,
             (query_text or "")[:500],
             hashlib.sha256((query_text or "").encode("utf-8")).hexdigest(),
             json.dumps(terms, ensure_ascii=False), scope,
             json.dumps(results, ensure_ascii=False),
             None if sufficient is None else (1 if sufficient else 0), reason,
             json.dumps(missing_topics, ensure_ascii=False), "[]", "",
             round(latency_ms, 2), actor, via_agent, _now(),
             chain_id, int(hop), action, parent_receipt_id,
             (reasoning_note or "")[:2000], decision, tool),
        )
        conn.commit()
    finally:
        conn.close()
    return receipt_id


def _open_gap(project_id: str, *, stage_key: str, task_id: str, receipt_id: str,
              gap_type: str, topic_key: str, query_text: str, detail: str) -> str:
    """Create a gap, or bump an existing open gap with the same topic."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id FROM memory_gaps WHERE project_id=? AND stage_key=? AND topic_key=?"
            " AND status='open' ORDER BY created_at DESC LIMIT 1",
            (project_id, stage_key, topic_key),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE memory_gaps SET hits=hits+1,receipt_id=?,query_text=?,detail=? WHERE id=?",
                (receipt_id, (query_text or "")[:500], detail[:500], row["id"]),
            )
            conn.commit()
            return row["id"]
        gap_id = _new_id("gap")
        conn.execute(
            "INSERT INTO memory_gaps(id,project_id,stage_key,task_id,receipt_id,gap_type,"
            "topic_key,query_text,detail,status,hits,closed_by_pages_json,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (gap_id, project_id, stage_key, task_id, receipt_id, gap_type, topic_key,
             (query_text or "")[:500], detail[:500], "open", 1, "[]", _now()),
        )
        conn.commit()
        return gap_id
    finally:
        conn.close()


def _judge_sufficiency(results: list[dict[str, Any]], q_terms: set[str],
                       missing: list[str]) -> tuple[bool, str]:
    """v0 rules: no_match / low_score / no_evidence / stale / ok."""
    if not results:
        return False, "no_match"
    answer_pages = [r for r in results if not r.get("cross_cutting")]
    if q_terms and not answer_pages:
        return False, "low_score"
    if answer_pages:
        best = max(r.get("overlap", 0) for r in answer_pages)
        # 一个词的命中可能只是泛词（如"合同"），要求至少 2 个词项重合；
        # 单关键词查询不受此限制。
        if q_terms and best <= 0:
            return False, "low_score"
        if q_terms and len(q_terms) > 1 and best < 2:
            return False, "weak_match"
    if all(not r.get("source_refs") for r in answer_pages):
        return False, "no_evidence"
    today = _today()
    bounded = [r for r in answer_pages if r.get("valid_until")]
    if bounded and len(bounded) == len(answer_pages) and all(r["valid_until"] < today for r in bounded):
        return False, "stale"
    return True, "ok"


def query(project_id: str, query_text: str, *, task_id: str = "",
          stage_key: str = "", k: int = 8, include_cross_cutting: bool = True,
          trigger: str = "explicit", session_id: str = "",
          actor: str = "", via_agent: str = "", record: bool = True,
          chain_id: str = "", hop: int = 0, parent_receipt_id: str = "",
          reasoning_note: str = "", action: str = "search",
          viewer: str = "", role: str = "") -> dict[str, Any]:
    """Search project wiki and always leave a retrieval receipt (WASP-Mem fast loop)."""
    ensure_schema()
    started = time.perf_counter()
    get_project(project_id)
    if task_id:
        task = get_task(task_id)
        if task["project_id"] != project_id:
            raise KnowledgeError("task does not belong to project")
        if task.get("knowledge_mode") in ("skills","auto"):
            raise KnowledgeError(
                "该任务为仅生效技能模式，Wiki 检索已关闭；请先读取当前项目的 active skills。")
        stage_key = stage_key or task["stage_key"]
    if stage_key and stage_key not in {key for key, _, _ in IPD_STAGES}:
        raise KnowledgeError(f"unknown stage_key: {stage_key}")
    q_terms = _tokens(query_text)
    switches = set(re.findall(r"\b([a-z_]\w*\s*=\s*(?:false|true|none))\b",query_text.lower()))
    switches = {re.sub(r"\s+", "", s) for s in switches}
    # A query naming a specific code identifier needs a page mentioning it.
    identifiers = set(re.findall(r"(?<![a-z0-9_])[a-z][a-z0-9]*_[a-z0-9_]+", query_text.lower()))
    rows = list_wiki_pages(project_id, stage_key=stage_key)
    conn = _connect()
    try:
        blocked = {r[0] for r in conn.execute("""
            SELECT e.derived_page_id FROM reuse_events e JOIN shared_versions s
            ON s.asset_id=e.asset_id AND s.version=e.version
            WHERE e.project_id=? AND e.derived_page_id IS NOT NULL AND s.state='withdrawn'
        """, (project_id,))}
    finally:
        conn.close()
    if include_cross_cutting:
        conn = _connect()
        try:
            extra = conn.execute(
                "SELECT * FROM wiki_pages WHERE project_id=? AND kind IN ('policy','preference')",
                (project_id,),
            ).fetchall()
        finally:
            conn.close()
        known = {row["id"] for row in rows}
        for row in extra:
            if row["id"] in known:
                continue
            item = dict(row)
            item["source_refs"] = json.loads(item.pop("source_refs_json") or "[]")
            item["_cross_cutting"] = True
            path = _content_root() / item["path"]
            item["body"] = _strip_frontmatter(path.read_text(encoding="utf-8")) if path.exists() else ""
            rows.append(item)
    if viewer:
        viewer_role = role or role_of(viewer)
        rows = [r for r in rows if _can_view(r, viewer, viewer_role)]
    scored = []
    covered: set[str] = set()
    for row in rows:
        if row["id"] in blocked or row["status"] in {"archived", "superseded"}:
            continue
        body_text = row.get("body", "") or ""
        # wiki_search 优先匹配页面名/别名/标签，再回落正文（Retrieval as Reasoning）
        strong_tokens = _tokens(" ".join([row["title"], *(row.get("aliases") or []),
                                          *(row.get("tags") or [])]))
        body_tokens = _tokens(body_text)
        if identifiers and row["kind"] not in {"policy","preference"}:
            names = set(re.findall(r"[a-z][a-z0-9_]*", " ".join([row["title"],body_text,*row["aliases"]]).lower()))
            if identifiers.isdisjoint(names):
                continue
        strong_hit = q_terms & strong_tokens
        body_hit = q_terms & body_tokens
        matched = strong_hit | body_hit
        overlap = len(matched)
        cross_cutting = (bool(row.get("_cross_cutting"))
                         or row["kind"] in {"policy", "preference"})
        if cross_cutting:
            row["_cross_cutting"] = True
        if q_terms and not matched and not cross_cutting:
            continue
        covered |= matched
        score = (5.0 * len(strong_hit) + 1.0 * len(body_hit)
                 + AUTHORITY_RANK.get(row["authority"], 0) / 100.0)
        if row["stage_key"] == stage_key:
            score += 2.0
        if row["status"] == "reviewed":
            score += 0.5
        scored.append((score, overlap, len(strong_hit), row))
    scored.sort(key=lambda p: (-p[0], p[3]["title"]))
    results = []
    for score, overlap, strong_n, row in scored[:max(1, k)]:
        body = row.get("body", "")
        results.append({
            "page_id": row["id"], "path": row["path"], "title": row["title"],
            "revision": row["revision"], "git_commit": row.get("git_commit", ""),
            "stage_key": row["stage_key"], "kind": row["kind"],
            "wiki_type": row.get("wiki_type", "untyped"),
            "up": row.get("up", ""),
            "tags": row.get("tags", []),
            "aliases": row.get("aliases", []),
            "authority": row["authority"], "status": row["status"],
            "score": round(score, 3), "overlap": overlap,
            "strong_overlap": strong_n,
            "cross_cutting": bool(row.get("_cross_cutting")),
            "valid_until": row.get("valid_until") or "",
            "snippet": body[:240],
            "source_refs": row["source_refs"],
        })
    missing = sorted(q_terms - covered)
    sufficient, reason = _judge_sufficiency(results, q_terms, missing)
    if sufficient and switches:
        returned = {item["page_id"] for item in results if not item["cross_cutting"]}
        def supports_options(row):
            text = " ".join([row["title"],row.get("body",""),*row.get("aliases",[])])
            actual = re.findall(r"\b([a-z_]\w*\s*=\s*(?:false|true|none))\b",text.lower())
            return switches.issubset({re.sub(r"\s+", "", s) for s in actual})
        if not any(r["id"] in returned and supports_options(r) for r in rows):
            sufficient, reason = False, "option_not_covered"
            missing = sorted(set(missing) | switches)
    latency_ms = (time.perf_counter() - started) * 1000
    receipt_id = ""
    gap_id = ""
    if record:
        receipt_id = _record_receipt(
            project_id, stage_key=stage_key, task_id=task_id, session_id=session_id,
            trigger=trigger, query_text=query_text, q_terms=q_terms,
            scope="stage" if stage_key else "all", results=results,
            sufficient=sufficient, reason=reason, missing_topics=missing,
            latency_ms=latency_ms, actor=actor, via_agent=via_agent,
            chain_id=chain_id, hop=hop, action=action,
            parent_receipt_id=parent_receipt_id, reasoning_note=reasoning_note,
            decision="sufficient" if sufficient else "", tool="memory_search",
        )
        if not sufficient:
            gap_type = {"no_match": "missing", "no_evidence": "no_evidence",
                        "stale": "stale"}.get(reason, "missing")
            topic = _norm_topic(missing[0] if missing else query_text)
            gap_id = _open_gap(
                project_id, stage_key=stage_key, task_id=task_id, receipt_id=receipt_id,
                gap_type=gap_type, topic_key=topic, query_text=query_text,
                detail="missing: " + ", ".join(missing[:8]) if missing else reason,
            )
    return {"stage_key": stage_key, "query": query_text, "results": results,
            "count": len(results), "receipt_id": receipt_id,
            "sufficient": sufficient, "sufficiency_reason": reason,
            "missing_topics": missing, "gap_id": gap_id, "chain_id": chain_id,
            "latency_ms": round(latency_ms, 2)}


# ---------------- Digest ----------------

@atomic_write
def digest(project_id: str, *, task_id: str, raw_ids: list[str],
           proposal: dict[str, Any] | None = None, dry_run: bool = True,
           mode: str = "agent_assisted") -> dict[str, Any]:
    ensure_schema()
    task = get_task(task_id)
    if task["project_id"] != project_id:
        raise KnowledgeError("task does not belong to project")
    for raw_id in raw_ids:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT id FROM raw_sources WHERE id=? AND project_id=?", (raw_id, project_id)
            ).fetchone()
        finally:
            conn.close()
        if not row:
            raise KnowledgeError(f"unknown raw source: {raw_id}")
    run_id = _new_id("digest")
    if not proposal:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO digest_runs(id,project_id,task_id,raw_ids_json,mode,status,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (run_id, project_id, task_id, json.dumps(raw_ids), mode, "needs_agent", _now()),
            )
            conn.commit()
        finally:
            conn.close()
        return {"digest_run_id": run_id, "status": "needs_agent",
                "message": "proposal is required; agent should extract page operations from raw sources"}

    pages = proposal.get("pages", [])
    if not isinstance(pages, list):
        raise KnowledgeError("proposal.pages must be a list")
    previews = []
    applied = []
    for op in pages:
        action = op.get("op", "create")
        if action not in {"create", "update"}:
            raise KnowledgeError(f"unsupported digest op: {action}")
        stage_key = op.get("stage_key") or task["stage_key"]
        refs = op.get("source_refs") or raw_ids
        if action == "create":
            previews.append({
                "op": "create", "stage_key": stage_key, "title": op.get("title", ""),
                "kind": op.get("kind", "method"), "source_refs": refs,
            })
            if not dry_run:
                page = create_wiki_page(
                    project_id, stage_key=stage_key, title=op.get("title", ""),
                    kind=op.get("kind", "method"), body=op.get("body", ""),
                    source_refs=refs, memory_scope=op.get("memory_scope", "long_term"),
                    authority=op.get("authority", "project"),
                    authority_ref=op.get("authority_ref", ""),
                    status=op.get("status", "draft"), confidence=op.get("confidence", "medium"),
                    valid_until=op.get("valid_until"), supersedes=op.get("supersedes"),
                    owner=op.get("owner", ""), topic_key=op.get("topic_key", ""),
                    llm_type=op.get("type") or op.get("llm_type"),
                    up=op.get("up", ""), tags=op.get("tags"),
                    edges=op.get("edges"), derived_from=op.get("derived_from"),
                    decided_at=op.get("decided_at"),
                    actor=op.get("actor", ""), via_agent=op.get("via_agent", ""),
                )
                applied.append(page["id"])
        else:
            page_id = op.get("page_id", "")
            if not page_id:
                raise KnowledgeError("update op requires page_id")
            existing = get_wiki_page(page_id)
            if existing["project_id"] != project_id:
                raise NotFound("unknown page in project")
            _check_revision(existing,op.get("base_revision"),op)
            previews.append({"op":"update","page_id":page_id,"title":existing["title"],
                             "base_revision":existing["revision"]})
            if not dry_run:
                updated = update_wiki_page(
                    page_id, base_revision=op["base_revision"], title=op.get("title"), body=op.get("body"),
                    kind=op.get("kind"), stage_key=stage_key, source_refs=refs,
                    memory_scope=op.get("memory_scope"), authority=op.get("authority"),
                    authority_ref=op.get("authority_ref"), status=op.get("status"),
                    confidence=op.get("confidence"), valid_until=op.get("valid_until"),
                    supersedes=op.get("supersedes"), owner=op.get("owner"),
                    topic_key=op.get("topic_key"),
                    llm_type=op.get("type") or op.get("llm_type"),
                    up=op.get("up"), tags=op.get("tags"), edges=op.get("edges"),
                    derived_from=op.get("derived_from"), decided_at=op.get("decided_at"),
                    actor=op.get("actor", ""), via_agent=op.get("via_agent", ""),
                )
                applied.append(updated["id"])
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO digest_runs(id,project_id,task_id,raw_ids_json,mode,status,proposal_json,"
            "applied_pages_json,created_at,applied_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (run_id, project_id, task_id, json.dumps(raw_ids), mode,
             "dry_run" if dry_run else "applied", json.dumps(proposal, ensure_ascii=False),
             json.dumps(applied), _now(), None if dry_run else _now()),
        )
        conn.commit()
    finally:
        conn.close()
    if not dry_run:
        _refresh_index(project_id)
    return {"digest_run_id": run_id, "status": "dry_run" if dry_run else "applied",
            "previews": previews, "applied_page_ids": applied}


# ---------------- Lint ----------------

def lint(project_id: str, *, record=True) -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    # 先记录索引/日志是否存在：list_wiki_pages 会触发 migrate 自动补文件，
    # 如果放在后面检查，缺失状态会被"自愈"掩盖，错误账本就记不到。
    root = _space_root(project_id)
    index_missing = not (root / "wiki" / "index.md").exists()
    log_missing = not (root / "wiki" / "log.md").exists()
    pages = list_wiki_pages(project_id)
    issues: list[dict[str, Any]] = []
    by_topic: dict[tuple, list[dict[str, Any]]] = {}
    page_paths = {p["path"] for p in pages}
    for page in pages:
        body = page.get("body", "")
        fm = _frontmatter(page.get("raw_text", ""))
        path = _content_root() / page["path"]
        if not path.exists():
            issues.append({"kind": "missing_file", "path": page["path"], "severity": "error"})
        wiki_type = page.get("wiki_type") or fm.get("type") or "untyped"
        if wiki_type == "untyped":
            issues.append({"kind": "untyped_page", "path": page["path"], "severity": "warning"})
        if not page.get("up") and not fm.get("up"):
            issues.append({"kind": "missing_up", "path": page["path"], "severity": "warning"})
        if page["kind"] != "decision" and not page["source_refs"]:
            issues.append({"kind": "missing_source", "path": page["path"], "severity": "error"})
        if page["kind"] == "policy" and not page["authority_ref"]:
            issues.append({"kind": "policy_missing_authority_ref", "path": page["path"], "severity": "error"})
        if page["kind"] == "preference" and page["memory_scope"] == "long_term":
            issues.append({"kind": "personal_preference_long_term", "path": page["path"], "severity": "warning"})
        if page["valid_until"] and page["valid_until"] < _today():
            issues.append({"kind": "stale_page", "path": page["path"], "severity": "warning"})
        if len(body.encode("utf-8")) > 12000:
            issues.append({"kind": "oversized_page", "path": page["path"], "severity": "warning"})
        if wiki_type == "analysis":
            if not page.get("derived_from"):
                issues.append({"kind": "analysis_missing_derived_from", "path": page["path"],
                               "severity": "error"})
            for section in ("Question", "Context", "Analysis", "Conclusion"):
                if section.lower() not in body.lower():
                    issues.append({"kind": "analysis_missing_section", "path": page["path"],
                                   "detail": section, "severity": "warning"})
        if wiki_type == "decision":
            if not page.get("decided_at"):
                issues.append({"kind": "decision_missing_decided_at", "path": page["path"],
                               "severity": "error"})
            for section in ("Decision", "Options considered", "Rejected alternatives"):
                if section.lower() not in body.lower():
                    issues.append({"kind": "decision_missing_section", "path": page["path"],
                                   "detail": section, "severity": "warning"})
        for target in re.findall(r"\[\[([^\]|#]+)", body):
            target = target.strip()
            candidates = {target, f"{target}.md"}
            if not any(p["path"].endswith(c) for c in candidates for p in pages):
                issues.append({"kind": "dead_link", "path": page["path"], "detail": target,
                               "severity": "warning"})
        for edge_key, targets in (page.get("edges") or {}).items():
            if edge_key == "source" or not isinstance(targets, list):
                continue
            for target in targets:
                target = str(target).strip()
                if target and not any(
                    p["path"].endswith(target) or p["path"].endswith(target + ".md")
                    or p["title"] == target for p in pages
                ):
                    issues.append({"kind": "dangling_typed_edge", "path": page["path"],
                                   "detail": f"{edge_key}->{target}", "severity": "warning"})
        key = (page["stage_key"], page["kind"], page["topic_key"] or page["title"].lower())
        by_topic.setdefault(key, []).append(page)
    if index_missing:
        issues.append({"kind": "missing_index", "path": "wiki/index.md", "severity": "error"})
    if log_missing:
        issues.append({"kind": "missing_log", "path": "wiki/log.md", "severity": "error"})
    for key, group in by_topic.items():
        if len(group) > 1:
            ranks = {p["authority"] for p in group}
            if len(ranks) > 1:
                issues.append({"kind": "authority_conflict", "stage_key": key[0],
                               "topic": key[2], "paths": [p["path"] for p in group],
                               "severity": "error"})
    status = "pass" if not any(i["severity"] == "error" for i in issues) else "issues"
    if record:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO lint_runs(id,project_id,status,issues_json,created_at) VALUES(?,?,?,?,?)",
                (_new_id("lint"), project_id, status, json.dumps(issues, ensure_ascii=False), _now()),
            )
            conn.commit()
        finally:
            conn.close()
    return {"project_id": project_id, "status": status, "issues": issues,
            "counts": {"error": sum(1 for i in issues if i["severity"] == "error"),
                       "warning": sum(1 for i in issues if i["severity"] == "warning")}}


# ---------------- Stage completion -> procedural memory wiki ----------------
#
# WASP-Mem (arXiv:2611.04003): when a stage ends the agent consolidates that
# stage's execution traces + feedback into the wiki; humans only supply the
# diagnosis. The platform owns evidence collection, validation, index/log/lint
# and Git commits. An LLM may propose the pages; without one the run stays
# `needs_agent` and the packet is handed to a DSH consolidator agent.

def _redact_text(text: str) -> str:
    """Cheap credential scrub before traces leave the platform for an LLM."""
    text = re.sub(r"sk-[A-Za-z0-9_-]{12,}", "[REDACTED]", text)
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]{12,}", "Bearer [REDACTED]", text)
    text = re.sub(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*\S+",
                  r"\1=[REDACTED]", text)
    return text


def _file_excerpt(project_id: str, content_path: str, limit: int = 3000) -> str:
    path = _content_root() / content_path
    if not path.exists() or not content_path:
        return ""
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return _redact_text(text[:limit])


def _stage_memory_packet(project_id: str, stage_key: str = "", *,
                         completion_summary: str = "") -> dict[str, Any]:
    """Bounded evidence packet handed to an LLM or a DSH consolidator agent."""
    project = get_project(project_id)
    # 单作用域：项目即作用域，不再有 IPD 阶段。
    stage = {"key": "", "name": "项目", "stage_key": "", "stage_name": "项目",
             "status": "completed"}
    all_tasks = list_tasks(project_id)
    tasks = all_tasks
    stage_task_ids = {t["id"] for t in tasks}
    raws = list_raw_sources(project_id)
    raw_items = []
    for raw in raws[:60]:
        raw_items.append({
            "id": raw["id"], "source_type": raw["source_type"],
            "task_id": raw["task_id"], "summary": raw["summary"],
            "feedback_id": raw.get("feedback_id"),
            "actor": raw["actor"], "via_agent": raw["via_agent"],
            "captured_at": raw["captured_at"],
            "redaction_status": raw["redaction_status"],
            "content": _file_excerpt(project_id, raw["content_path"]),
        })
    pages = list_wiki_pages(project_id)
    page_items = []
    for page in pages[:60]:
        page_items.append({
            "id": page["id"], "revision": page["revision"], "title": page["title"], "kind": page["kind"],
            "type": page.get("wiki_type") or "untyped",
            "status": page["status"],
            "source_refs": page.get("source_refs") or [],
            "topic_key": page.get("topic_key") or "",
            "derived_from": page.get("derived_from") or [],
            "body": (page.get("body") or "")[:1500],
        })
    guidance = _schema_content(project_id, "beyond_memory_prompt") or ""
    open_gaps = list_memory_gaps(project_id, status="open")
    suspects = suspect_pages(project_id)
    failures = [f for f in list_feedback(project_id, limit=50) if f["outcome"] == "failure"]
    return {
        "project": {
            "id": project["project"]["id"], "name": project["project"]["name"],
            "owner": project["project"]["owner"],
            "description": project["project"]["description"],
        },
        "stage": {
            "key": "", "name": "项目",
            "gate": "", "status": "completed",
            "started_at": project["project"].get("created_at"),
            "ended_at": _now(),
        },
        "completion_summary": completion_summary,
        "tasks": [{
            "id": t["id"], "title": t["title"], "description": t["description"],
            "status": t["status"], "outcome": t["outcome"],
            "completion_summary": t["completion_summary"], "owner": t["owner"],
            "agent_session_id": t["agent_session_id"],
            "completed_at": t["completed_at"],
        } for t in tasks[:80]],
        "raw_sources": raw_items,
        "existing_pages": page_items,
        "raw_ids": [r["id"] for r in raws],
        "allowed_kinds": sorted(PAGE_KINDS),
        "allowed_types": sorted(WIKI_TYPES),
        "free_form": True,
        "open_gaps": open_gaps,
        "suspect_pages": suspects,
        "recent_failures": failures,
        "memory_stats": memory_stats(project_id, stage_key=stage_key),
        "error_book_constraints": error_book_constraints(project_id),
        "error_book_open": len(error_book_list(project_id)),
        "instructions": STAGE_MEMORY_RULES + "\n每项 update 必须带所读页面 revision 作为 base_revision。冲突时重新预览并请用户合并。",
        "schema_guidance": guidance[:6000],
    }


def _schema_content(project_id: str, doc_type: str) -> str:
    path = _schema_path(project_id, doc_type)
    if path.exists():
        return path.read_text(encoding="utf-8")
    return _default_schema_docs().get(doc_type, "")


def _start_consolidation_run(project_id: str, stage_key: str, trigger: str,
                             packet: dict[str, Any]) -> str:
    ensure_schema()
    run_id = _new_id("consol")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO stage_consolidations(id,project_id,stage_key,trigger,status,"
            "packet_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (run_id, project_id, stage_key, trigger, "pending",
             json.dumps(packet, ensure_ascii=False), _now()),
        )
        conn.commit()
    finally:
        conn.close()
    return run_id


def _finish_consolidation_run(run_id: str, status: str, *,
                              proposal: dict[str, Any] | None = None,
                              applied: list[str] | None = None,
                              error: str = "", confirmed_by: str = "",
                              confirmation_note: str = "") -> None:
    if status not in CONSOLIDATION_STATUSES:
        status = "failed"
    conn = _connect()
    try:
        conn.execute(
            "UPDATE stage_consolidations SET status=?,proposal_json=?,applied_pages_json=?,"
            "error=?,applied_at=?,confirmed_by=?,confirmation_note=? WHERE id=?",
            (status, json.dumps(proposal or {}, ensure_ascii=False),
             json.dumps(applied or [], ensure_ascii=False), error,
             None if status in {"pending", "needs_agent", "needs_confirmation"} else _now(),
             confirmed_by, confirmation_note, run_id),
        )
        conn.commit()
    finally:
        conn.close()


def _parse_proposal(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise KnowledgeError("LLM returned an empty proposal")
    body = text.strip()
    if body.startswith("```"):
        body = re.sub(r"^```[a-zA-Z]*\s*", "", body)
        body = re.sub(r"\s*```$", "", body)
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        start, end = body.find("{"), body.rfind("}")
        if start < 0 or end <= start:
            raise KnowledgeError("LLM proposal is not JSON")
        try:
            data = json.loads(body[start:end + 1])
        except json.JSONDecodeError as exc:
            raise KnowledgeError(f"LLM proposal is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
        raise KnowledgeError('LLM proposal must be {"pages": [...]}')
    return data


def _llm_stage_proposal(packet: dict[str, Any]) -> dict[str, Any]:
    try:
        client = llm_mod.get_llm()
    except Exception as exc:  # bad provider / missing key
        raise KnowledgeError(f"LLM unavailable: {exc}") from exc
    if client is None:
        raise KnowledgeError(
            "LLM is not configured (LLM_PROVIDER=none); use the agent consolidation path"
        )
    user_payload = json.dumps(packet, ensure_ascii=False)
    text = client.chat(
        [{"role": "system", "content": _stage_memory_system_prompt()},
         {"role": "user", "content": "项目记忆包（JSON）：\n" + user_payload}],
        temperature=0.2, max_tokens=4000,
    )
    return _parse_proposal(text)


def _require_sections(body: str, sections: list[str], wiki_type: str) -> None:
    missing = [s for s in sections if s.lower() not in body.lower()]
    if missing:
        raise KnowledgeError(
            f"{wiki_type} page body is missing sections: {', '.join(missing)}"
        )


def _proposal_op_fields(op: dict[str, Any], stage_key: str, raw_ids: set[str],
                        existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate one proposal op and return normalized page fields."""
    action = op.get("op", "create")
    if action not in {"create", "update"}:
        raise KnowledgeError(f"unsupported op: {action}")
    op_stage = op.get("stage_key") or stage_key
    if op_stage != stage_key:
        raise KnowledgeError(f"page stage_key must be {stage_key}, got {op_stage}")
    source_refs = op.get("source_refs")
    if source_refs is None:
        source_refs = (existing or {}).get("source_refs") or []
    if not isinstance(source_refs, list) or not source_refs:
        raise KnowledgeError("every page needs at least one source_ref")
    unknown = [r for r in source_refs if r not in raw_ids]
    if unknown:
        raise KnowledgeError(f"unknown raw source_refs: {', '.join(map(str, unknown))}")

    kind = str(op.get("kind") or (existing or {}).get("kind") or "method").strip()
    if not kind:
        raise KnowledgeError("page kind must not be empty")
    wiki_type = (op.get("type") or op.get("llm_type")
                 or (existing or {}).get("wiki_type")
                 or KIND_TO_WIKI_TYPE.get(kind, "untyped") or "untyped")
    wiki_type = str(wiki_type).strip() or "untyped"
    body = op.get("body") or (existing or {}).get("body") or ""
    if not isinstance(body, str) or not body.strip():
        raise KnowledgeError("page body is required")
    if len(body.encode("utf-8")) > 12000:
        raise KnowledgeError("page body is too large (limit 12KB)")
    status = op.get("status") or (existing or {}).get("status") or "draft"
    if status not in PAGE_STATUSES:
        raise KnowledgeError(f"unknown page status: {status}")
    memory_scope = op.get("memory_scope") or (existing or {}).get("memory_scope") or "long_term"
    if memory_scope not in MEMORY_SCOPES:
        raise KnowledgeError(f"unknown memory_scope: {memory_scope}")
    authority = op.get("authority") or (existing or {}).get("authority") or "project"
    if authority not in AUTHORITIES:
        raise KnowledgeError(f"unknown authority: {authority}")
    authority_ref = op.get("authority_ref")
    if authority_ref is None:
        authority_ref = (existing or {}).get("authority_ref") or ""
    derived_from = op.get("derived_from")
    if derived_from is None:
        derived_from = (existing or {}).get("derived_from") or []
    decided_at = op.get("decided_at")
    if decided_at is None:
        decided_at = (existing or {}).get("decided_at")
    # WASP-Mem Free Form: 章节与 derived_from / decided_at 只是建议，
    # 缺了由 lint 提示，不阻止写入（硬门禁只剩「证据真实」与「人确认」）。
    return {
        "action": action, "stage_key": stage_key, "title": (op.get("title") or "").strip(),
        "kind": kind, "wiki_type": wiki_type, "body": body,
        "source_refs": source_refs, "status": status, "memory_scope": memory_scope,
        "authority": authority, "authority_ref": authority_ref,
        "confidence": op.get("confidence") or (existing or {}).get("confidence") or "medium",
        "topic_key": op.get("topic_key", (existing or {}).get("topic_key") or ""),
        "tags": op.get("tags") if op.get("tags") is not None
        else (existing or {}).get("tags") or [],
        "aliases": op.get("aliases") if op.get("aliases") is not None
        else (existing or {}).get("aliases") or [],
        "access": op.get("access") or (existing or {}).get("access") or "team",
        "edges": op.get("edges") if op.get("edges") is not None
        else (existing or {}).get("edges") or {},
        "derived_from": derived_from,
        "decided_at": decided_at,
        "up": op.get("up"),
    }


@atomic_write
def _apply_stage_proposal(project_id: str, stage_key: str, proposal: dict[str, Any], *,
                          dry_run: bool, actor: str = "", via_agent: str = ""
                          ) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    raw_ids = {r["id"] for r in list_raw_sources(project_id)}
    pages = list_wiki_pages(project_id)
    by_id = {p["id"]: p for p in pages}
    by_title = {(p["stage_key"], p["kind"], p["title"]): p for p in pages}
    by_topic = {(p["stage_key"], p["kind"], p["topic_key"]): p
                for p in pages if p.get("topic_key")}
    ops = proposal.get("pages") if isinstance(proposal, dict) else None
    if not isinstance(ops, list):
        raise KnowledgeError("proposal.pages must be a list")
    previews: list[dict[str, Any]] = []
    applied: list[str] = []
    rejected: list[dict[str, Any]] = []
    for index, op in enumerate(ops):
        try:
            if not isinstance(op, dict):
                raise KnowledgeError("page op must be an object")
            action = op.get("op", "create")
            existing = None
            if action == "update":
                page_id = op.get("page_id") or ""
                existing = by_id.get(page_id)
                if not existing or existing["project_id"] != project_id:
                    raise KnowledgeError(f"update target page not found: {page_id}")
                _check_revision(existing,op.get("base_revision"),op)
                if existing["stage_key"] != stage_key:
                    raise KnowledgeError(
                        f"page {page_id} belongs to stage {existing['stage_key']}")
            fields = _proposal_op_fields(op, stage_key, raw_ids, existing)
            if action == "create":
                title = fields["title"]
                if not title:
                    raise KnowledgeError("create op requires a title")
                duplicate = by_title.get((stage_key, fields["kind"], title))
                if duplicate is None and fields["topic_key"]:
                    duplicate = by_topic.get((stage_key, fields["kind"], fields["topic_key"]))
                if duplicate is not None:
                    previews.append({"op": "skip_duplicate", "index": index,
                                     "title": title, "existing_page_id": duplicate["id"]})
                    continue
                previews.append({"op": "create", "index": index, "title": title,
                                 "kind": fields["kind"], "type": fields["wiki_type"],
                                 "source_refs": fields["source_refs"]})
                if not dry_run:
                    page = create_wiki_page(
                        project_id, stage_key=stage_key, title=title,
                        kind=fields["kind"], body=fields["body"],
                        source_refs=fields["source_refs"],
                        memory_scope=fields["memory_scope"],
                        authority=fields["authority"],
                        authority_ref=fields["authority_ref"], status=fields["status"],
                        confidence=fields["confidence"], owner="",
                        topic_key=fields["topic_key"], llm_type=fields["wiki_type"],
                        up=fields["up"] or "", tags=fields["tags"],
                        aliases=fields["aliases"], access=fields["access"], edges=fields["edges"],
                        derived_from=fields["derived_from"], decided_at=fields["decided_at"],
                        actor=actor, via_agent=via_agent,
                    )
                    applied.append(page["id"])
                    _set_page_loop_fields(page["id"], provenance=op.get("provenance"),
                                          revision_state="none")
                    by_title[(stage_key, page["kind"], page["title"])] = page
                    if page.get("topic_key"):
                        by_topic[(stage_key, page["kind"], page["topic_key"])] = page
            else:
                previews.append({"op": "update", "index": index,
                                 "page_id": existing["id"], "title": existing["title"], "base_revision":existing["revision"],
                                 "type": fields["wiki_type"]})
                if not dry_run:
                    updated = update_wiki_page(
                        existing["id"], base_revision=op["base_revision"], body=fields["body"], kind=fields["kind"],
                        stage_key=stage_key, source_refs=fields["source_refs"],
                        memory_scope=fields["memory_scope"],
                        authority=fields["authority"],
                        authority_ref=fields["authority_ref"], status=fields["status"],
                        confidence=fields["confidence"], topic_key=fields["topic_key"],
                        llm_type=fields["wiki_type"], up=fields["up"] or None,
                        tags=fields["tags"], aliases=fields["aliases"], access=fields["access"], edges=fields["edges"],
                        derived_from=fields["derived_from"], decided_at=fields["decided_at"],
                        actor=actor, via_agent=via_agent,
                    )
                    applied.append(updated["id"])
                    _set_page_loop_fields(updated["id"], provenance=op.get("provenance"),
                                          revision_state="applied")
        except (MissingRevision,Conflict):
            raise
        except KnowledgeError as exc:
            rejected.append({"index": index, "reason": str(exc)})
    if not dry_run and rejected and applied:
        raise KnowledgeError("batch rejected: "+str(rejected))
    if applied and not dry_run:
        _close_gaps_for_pages(project_id, stage_key, applied)
    return previews, applied, rejected


def _set_page_loop_fields(page_id: str, *, provenance: str | None,
                          revision_state: str | None = None) -> None:
    """Write provenance / revision_state without touching the page body."""
    prov = provenance if provenance in {"observed", "inferred", "needs_human"} else None
    conn = _connect()
    try:
        if prov and revision_state:
            conn.execute("UPDATE wiki_pages SET provenance=?,revision_state=? WHERE id=?",
                         (prov, revision_state, page_id))
        elif prov:
            conn.execute("UPDATE wiki_pages SET provenance=? WHERE id=?", (prov, page_id))
        elif revision_state:
            conn.execute("UPDATE wiki_pages SET revision_state=? WHERE id=?",
                         (revision_state, page_id))
        conn.commit()
    finally:
        conn.close()


def _close_gaps_for_pages(project_id: str, stage_key: str, page_ids: list[str]) -> list[str]:
    """Close open gaps whose topic is covered by the pages just written."""
    pages = {p["id"]: p for p in list_wiki_pages(project_id, stage_key)}
    gaps = list_memory_gaps(project_id, stage_key=stage_key, status="open")
    closed: list[str] = []
    for gap in gaps:
        topic = (gap.get("topic_key") or "").strip()
        if not topic:
            continue
        gap_tokens = _tokens(topic)
        for page_id in page_ids:
            page = pages.get(page_id)
            if not page:
                continue
            hay = (page.get("title") or "") + " " + (page.get("topic_key") or "")
            page_tokens = _tokens(hay + " " + (page.get("body") or ""))
            covered = topic in hay or bool(gap_tokens and gap_tokens <= page_tokens)
            if covered:
                close_memory_gap(gap["id"], status="closed", closed_by=[page_id],
                                 note="covered by " + (page.get("title") or page_id))
                closed.append(gap["id"])
                break
    return closed


def stage_memory_packet(project_id: str, stage_key: str = "",
                        completion_summary: str = "") -> dict[str, Any]:
    """Return the bounded evidence packet for a stage (agent consolidation path)."""
    ensure_schema()
    return _stage_memory_packet(project_id, stage_key,
                                completion_summary=completion_summary)


def _auto_consolidate_enabled() -> bool:
    return (os.environ.get("STAGE_CONSOLIDATION_AUTO", "0").strip().lower()
            in {"1", "true", "yes", "on"})


def consolidate_stage(project_id: str, stage_key: str = "", *,
                      proposal: dict[str, Any] | None = None,
                      auto: bool = True, dry_run: bool = False,
                      actor: str = "", via_agent: str = "",
                      run_id: str = "", packet: dict[str, Any] | None = None,
                      completion_summary: str = "",
                      confirmed_by: str = "",
                      confirmation_note: str = "") -> dict[str, Any]:
    """Consolidate a stage's traces into Wiki pages.

    proposal: an explicit proposal (agent path); when omitted, `auto` asks the
    configured LLM. `dry_run` previews without writing. Writing to team memory
    requires `confirmed_by` (the human who looked at the draft): without it the
    call returns `needs_confirmation` with previews and writes nothing.
    The run is recorded even when it ends as `needs_agent` / `needs_confirmation`
    / `failed`.
    """
    ensure_schema()
    get_project(project_id)
    packet = packet or _stage_memory_packet(
        project_id, stage_key, completion_summary=completion_summary)
    if not run_id:
        run_id = _start_consolidation_run(project_id, stage_key, "manual", packet)
    if proposal is None:
        if not auto:
            _finish_consolidation_run(run_id, "needs_agent")
            return {"run_id": run_id, "status": "needs_agent",
                    "stage_key": stage_key, "packet": packet,
                    "message": "no LLM proposal; hand this packet to a consolidator agent "
                               "and call consolidate with its proposal"}
        try:
            proposal = _llm_stage_proposal(packet)
        except Exception as exc:
            _finish_consolidation_run(run_id, "failed", error=str(exc))
            return {"run_id": run_id, "status": "failed", "stage_key": stage_key,
                    "error": str(exc), "packet": packet}
    if proposal is not None and not dry_run and not (confirmed_by or "").strip():
        previews, _, rejected = _apply_stage_proposal(
            project_id, stage_key, proposal, dry_run=True,
            actor=actor, via_agent=via_agent)
        if not previews and rejected:
            _finish_consolidation_run(
                run_id, "failed", proposal=proposal,
                error="; ".join(r["reason"] for r in rejected))
            return {
                "run_id": run_id, "status": "failed", "stage_key": stage_key,
                "proposal": proposal, "previews": previews, "applied_pages": [],
                "rejected": rejected, "lint": None,
                "error": "proposal has no valid page operation; fix the rejected ops",
            }
        _finish_consolidation_run(
            run_id, "needs_confirmation", proposal=proposal,
            error="waiting for human confirmation", confirmation_note=confirmation_note)
        return {
            "run_id": run_id, "status": "needs_confirmation", "stage_key": stage_key,
            "proposal": proposal, "previews": previews, "applied_pages": [],
            "rejected": rejected, "lint": None,
            "message": "draft is not written yet: show it to the user, collect "
                       "supplements, then call again with confirmed_by=<user>",
        }
    try:
        previews, applied, rejected = _apply_stage_proposal(
            project_id, stage_key, proposal, dry_run=dry_run,
            actor=actor, via_agent=via_agent)
    except (MissingRevision, Conflict) as exc:
        _finish_consolidation_run(run_id, "failed", proposal=proposal, error=str(exc))
        raise
    except Exception as exc:
        _finish_consolidation_run(run_id, "failed", proposal=proposal, error=str(exc))
        return {"run_id": run_id, "status": "failed", "stage_key": stage_key,
                "error": str(exc), "proposal": proposal}
    status = "dry_run" if dry_run else "applied"
    lint_result = lint(project_id) if applied else None
    if not applied and rejected and not previews:
        status = "failed"
    _finish_consolidation_run(run_id, status, proposal=proposal, applied=applied,
                              error="; ".join(r["reason"] for r in rejected),
                              confirmed_by=confirmed_by if status == "applied" else "",
                              confirmation_note=confirmation_note)
    record_activity(project_id, actor=actor or confirmed_by or "", via_agent=via_agent,
                    action="consolidation.apply" if status == "applied" else "consolidation.preview",
                    subject_type="project", subject_id=project_id,
                    detail=f"写入 {len(applied)} 页，拒绝 {len(rejected)}")
    return {
        "run_id": run_id, "status": status, "stage_key": stage_key,
        "proposal": proposal, "previews": previews, "applied_pages": applied,
        "rejected": rejected, "lint": lint_result,
    }


def complete_stage(project_id: str, stage_key: str = "", *, summary: str = "",
                   auto: bool | None = None, dry_run: bool = False,
                   actor: str = "", via_agent: str = "",
                   confirmed_by: str = "", confirmation_note: str = "") -> dict[str, Any]:
    """项目级整理：把项目当前的轨迹/反馈/缺口整理成 Wiki 页面（无人确认不落盘）。"""
    ensure_schema()
    get_project(project_id)
    packet = _stage_memory_packet(project_id, "", completion_summary=summary)
    run_id = _start_consolidation_run(project_id, "", "project_digest", packet)
    auto = _auto_consolidate_enabled() if auto is None else auto
    result = consolidate_stage(project_id, "", proposal=None, auto=auto,
                               dry_run=dry_run, actor=actor, via_agent=via_agent,
                               run_id=run_id, packet=packet,
                               confirmed_by=confirmed_by,
                               confirmation_note=confirmation_note)
    result["packet"] = packet
    result["stage"] = {"key": "", "status": "completed",
                       "already_completed": False, "ended_at": _now()}
    record_activity(project_id, actor=actor, via_agent=via_agent, action="digest.complete",
                    subject_type="project", subject_id=project_id,
                    detail=summary or "项目整理")
    return result


def list_stage_consolidations(project_id: str, stage_key: str = "") -> list[dict[str, Any]]:
    ensure_schema()
    get_project(project_id)
    sql = "SELECT * FROM stage_consolidations WHERE project_id=?"
    params: list[Any] = [project_id]
    if stage_key:
        sql += " AND stage_key=?"
        params.append(stage_key)
    sql += " ORDER BY created_at DESC, rowid DESC"
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()
    for row in rows:
        row["proposal"] = json.loads(row.pop("proposal_json") or "{}")
        row["applied_pages"] = json.loads(row.pop("applied_pages_json") or "[]")
        row.pop("packet_json", None)
    return rows


def stage_memory_view_model(project_id: str, stage_key: str = "", run_id: str = "",
                            proposal: dict[str, Any] | None = None) -> dict[str, Any]:
    """View model for the chat/HTML stage-memory page.

    Works for a draft (proposal passed explicitly), a recorded run, and pages
    that were already applied. Rendering lives in `stage_memory_render`.
    """
    ensure_schema()
    project = get_project(project_id)
    if stage_key:
        raise KnowledgeError("IPD stages have been removed; do not pass stage_key")
    # 单作用域占位：没有阶段实体了，但视图仍要一个「项目」作用域来描述这份整理。
    stage = {"id": None, "project_id": project_id, "stage_key": "",
             "stage_name": "项目", "seq": 1, "status": "active", "ended_at": None}
    conn = _connect()
    try:
        if run_id:
            row = conn.execute(
                "SELECT * FROM stage_consolidations WHERE id=? AND project_id=?",
                (run_id, project_id)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM stage_consolidations WHERE project_id=? AND stage_key=?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (project_id, stage_key)).fetchone()
    finally:
        conn.close()
    run = dict(row) if row else {}
    packet: dict[str, Any] = {}
    if run.get("packet_json"):
        try:
            packet = json.loads(run["packet_json"]) or {}
        except json.JSONDecodeError:
            packet = {}
    run.pop("packet_json", None)
    if run.get("proposal_json") is not None:
        try:
            run["proposal"] = json.loads(run.pop("proposal_json") or "{}")
        except json.JSONDecodeError:
            run["proposal"] = {}
    if run.get("applied_pages_json") is not None:
        try:
            run["applied_pages"] = json.loads(run.pop("applied_pages_json") or "[]")
        except json.JSONDecodeError:
            run["applied_pages"] = []

    existing = {p["id"]: p for p in list_wiki_pages(project_id)}
    if proposal is None:
        proposal = run.get("proposal") or {}
    ops = proposal.get("pages") or []
    pages: list[dict[str, Any]] = []
    for op in ops:
        if not isinstance(op, dict):
            continue
        base = existing.get(op.get("page_id") or "") or {}
        refs = op.get("source_refs")
        pages.append({
            "op": op.get("op", "create"),
            "page_id": op.get("page_id") or base.get("id") or "",
            "title": (op.get("title") or base.get("title") or "(未命名页面)").strip(),
            "kind": op.get("kind") or base.get("kind") or "procedure",
            "type": (op.get("type") or op.get("llm_type")
                     or base.get("wiki_type") or ""),
            "status": op.get("status") or base.get("status") or "draft",
            "confidence": op.get("confidence") or base.get("confidence") or "medium",
            "source_refs": refs if refs is not None else (base.get("source_refs") or []),
            "body": op.get("body") or (base.get("body") or ""),
        })
    if not pages:
        for page_id in (run.get("applied_pages") or []):
            base = existing.get(page_id)
            if not base:
                continue
            pages.append({
                "op": "create", "page_id": page_id, "title": base["title"],
                "kind": base["kind"], "type": base.get("wiki_type") or "",
                "status": base["status"], "confidence": base.get("confidence") or "medium",
                "source_refs": base.get("source_refs") or [],
                "body": base.get("body") or "",
            })

    raw_items = packet.get("raw_sources") or []
    if not raw_items:
        fresh = _stage_memory_packet(project_id, stage_key)
        raw_items = fresh.get("raw_sources") or []
    evidence = [{
        "id": raw.get("id"), "source_type": raw.get("source_type"),
        "summary": raw.get("summary") or "", "stage_key": raw.get("stage_key") or stage_key,
        "actor": raw.get("actor") or "",
    } for raw in raw_items[:60]]

    lint_result = lint(project_id)
    status = run.get("status") or ("dry_run" if pages else "needs_agent")
    return {
        "project": {"id": project["project"]["id"], "name": project["project"]["name"]},
        "stage": {"key": stage["stage_key"], "name": stage["stage_name"],
                  "status": stage["status"], "ended_at": stage["ended_at"]},
        "run": {"id": run.get("id") or "", "status": status,
                "trigger": run.get("trigger") or "",
                "created_at": run.get("created_at") or "",
                "applied_at": run.get("applied_at") or "",
                "confirmed_by": run.get("confirmed_by") or "",
                "confirmation_note": run.get("confirmation_note") or "",
                "error": run.get("error") or ""},
        "is_preview": status in {"dry_run", "needs_confirmation", "needs_agent"},
        "pages": pages,
        "evidence": evidence,
        "lint": lint_result,
        "counts": {"pages": len(pages), "evidence": len(evidence)},
        "open_gaps": list_memory_gaps(project_id, stage_key=stage_key, status="open"),
        "suspect_pages": suspect_pages(project_id),
        "memory_stats": memory_stats(project_id, stage_key=stage_key),
    }


def _maybe_complete_stage_after_task(task: dict[str, Any]) -> dict[str, Any] | None:
    """IPD 阶段已移除：任务完成不再触发阶段收口。"""
    return None


# 旧实现保留在下方仅作参考，入口已短路。
def _unused_stage_auto_complete(task: dict[str, Any]) -> dict[str, Any] | None:
    """Called after a task completes: finish the stage once all tasks are done."""
    project_id = task["project_id"]
    stage_key = task["stage_key"]
    tasks = [t for t in list_tasks(project_id) if t["stage_key"] == stage_key]
    if not tasks or any(t["status"] != "done" for t in tasks):
        return None
    project = get_project(project_id)
    stage = next((s for s in (project.get("stages") or []) if s["stage_key"] == stage_key), None)
    if stage is None or stage["status"] == "completed":
        return None
    try:
        return complete_stage(
            project_id, stage_key, summary=f"任务全部完成：{task['title']}",
            auto=_auto_consolidate_enabled(), actor=task.get("owner", ""),
            via_agent="task-flow",
        )
    except Exception as exc:  # stage completion must not break task completion
        return {"status": "failed", "error": str(exc), "stage_key": stage_key}


def _frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}
    try:
        data = yaml.safe_load(text[4:end])
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _strip_frontmatter(text: str) -> str:
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---", 4)
    if end < 0:
        return text
    return text[end + 4:].lstrip("\n")


# ---------------- Candidates ----------------

def create_candidate(project_id: str, *, page_ids: list[str], target_resource_type: str,
                     title: str, abstract: str = "", scope: str = "",
                     evidence_refs: list[str] | None = None, proposed_by: str = "",
                     skill_body: str = "", validation_cases: list[str] | None = None) -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    if not page_ids:
        raise KnowledgeError("page_ids is required")
    pages = []
    for page_id in page_ids:
        page = get_wiki_page(page_id)
        if page["project_id"] != project_id:
            raise KnowledgeError("page does not belong to project")
        if page["memory_scope"] != "long_term":
            raise KnowledgeError(f"page {page_id} is not long_term")
        if page["authority"] == "personal":
            raise KnowledgeError(f"personal page {page_id} cannot become a candidate")
        pages.append(page)
    trial = None
    if skill_body or validation_cases:
        import wiki_skill
        if target_resource_type != "skill":
            raise KnowledgeError("仅技能候选可提交验证集")
        title = title.strip()
        trial = wiki_skill.freeze(project_id,pages,title,skill_body,[x.strip() for x in validation_cases or []])
    candidate_id = _new_id("cand")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO knowledge_candidates(id,project_id,target_resource_type,title,abstract,scope,"
            "page_ids_json,evidence_refs_json,status,proposed_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (candidate_id, project_id, target_resource_type, title, abstract, scope,
             json.dumps(page_ids), json.dumps(evidence_refs or []), "proposed", proposed_by, _now()),
        )
        if trial:
            conn.execute("INSERT INTO wiki_skill_trials(candidate_id,snapshot) VALUES(?,?)",
                         (candidate_id,json.dumps(trial,ensure_ascii=False)))
        conn.commit()
    finally:
        conn.close()
    return get_candidate(candidate_id)


def get_candidate(candidate_id: str) -> dict[str, Any]:
    import wiki_skill
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM knowledge_candidates WHERE id=?", (candidate_id,)).fetchone()
        trial = wiki_skill.trial(conn,candidate_id)
    finally:
        conn.close()
    if not row:
        raise NotFound(f"candidate not found: {candidate_id}")
    out = dict(row)
    if trial:
        out["trial"] = trial
    out["page_ids"] = json.loads(out.pop("page_ids_json") or "[]")
    out["evidence_refs"] = json.loads(out.pop("evidence_refs_json") or "[]")
    return out


def list_candidates(project_id: str) -> list[dict[str, Any]]:
    import wiki_skill
    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM knowledge_candidates WHERE project_id=? ORDER BY created_at DESC", (project_id,)
        ).fetchall()
        trials = {r["id"]:wiki_skill.trial(conn,r["id"]) for r in rows}
        if any(trials.values()):
            for record in conn.execute("""SELECT t.id,t.title,c.packet,c.status FROM task_consolidations c
                    JOIN project_tasks t ON t.id=c.task_id
                    WHERE t.project_id=? AND t.knowledge_mode IN ('skills','auto') AND t.task_kind='work'
                    ORDER BY t.completed_at DESC""",(project_id,)):
                for use in json.loads(record["packet"]).get("skill_feedback", []):
                    trial = trials.get(use["candidate_id"])
                    if trial and trial["digest"] == use["digest"]:
                        trial.setdefault("usage", []).append(dict(task_id=record["id"],
                            title=record["title"], status=record["status"],
                            failed=sum(e["exit_code"] != 0 for e in use["tests"]),
                            count=len(use["tests"])))
    finally:
        conn.close()
    out = []
    for row in rows:
        item = dict(row)
        if trials[item["id"]]:
            item["trial"] = trials[item["id"]]
        item["page_ids"] = json.loads(item.pop("page_ids_json") or "[]")
        item["evidence_refs"] = json.loads(item.pop("evidence_refs_json") or "[]")
        out.append(item)
    return out


@atomic_write
def review_candidate(candidate_id: str, action: str, reviewer: str, comment: str = "",
                     validation_task_id: str = "") -> dict[str, Any]:
    ensure_schema()
    if action not in {"accept", "reject", "review"}:
        raise KnowledgeError("action must accept/reject/review")
    candidate = get_candidate(candidate_id)
    status = {"accept": "accepted", "reject": "rejected", "review": "reviewing"}[action]
    trial = None
    report = None
    conn = _connect()
    try:
        if candidate.get("trial"):
            import wiki_skill
            trial = wiki_skill.trial(conn,candidate_id)
            state = conn.execute("SELECT status FROM knowledge_candidates WHERE id=?", (candidate_id,)).fetchone()[0]
            if state not in ("proposed","reviewing"):
                raise Conflict("候选已处理，请查看验证记录")
            if action == "accept":
                if not validation_task_id:
                    raise KnowledgeError("请指定独立的验证任务")
                report = wiki_skill.compare(conn,candidate,trial,validation_task_id)
                if report["improved"] or report.get("revalidated"):
                    conn.execute("UPDATE wiki_skill_trials SET active=0 WHERE candidate_id=?",
                                 (trial["baseline_id"],))
                else:
                    status = "rejected"
                conn.execute("UPDATE wiki_skill_trials SET report=?,active=? WHERE candidate_id=?",
                             (json.dumps(report,ensure_ascii=False),int(status=="accepted"),candidate_id))
        conn.execute(
            "UPDATE knowledge_candidates SET status=?,reviewed_by=?,review_comment=?,reviewed_at=? WHERE id=?",
            (status, reviewer, comment, _now(), candidate_id),
        )
        if trial and action in {"accept", "reject"}:
            import wiki_skill
            wiki_skill.record_impact(conn, candidate, trial, report, reviewer, status, comment)
        conn.commit()
    finally:
        conn.close()
    return get_candidate(candidate_id)


def candidate_promotion_payload(candidate_id: str, submitted_by: str = "") -> dict[str, Any]:
    """Return the payload the caller should submit to the existing resource API."""
    ensure_schema()
    candidate = get_candidate(candidate_id)
    if candidate["status"] not in {"accepted", "promoted"}:
        raise KnowledgeError("candidate must be accepted before promotion")
    if candidate.get("trial"):
        import wiki_skill
        from contextlib import closing
        with closing(_connect()) as conn:
            trial = wiki_skill.trial(conn,candidate_id)
            if not trial["active"]:
                raise Conflict("该候选已被新的验证版本替代")
            wiki_skill.check_sources(conn,candidate,trial)
            body = trial["body"]
    else:
        pages = [get_wiki_page(pid) for pid in candidate["page_ids"]]
        body = "\n\n".join(p["body"] for p in pages)
    return {
        "name": candidate["title"],
        "type": candidate["target_resource_type"],
        "submitted_by": submitted_by,
        "content": body,
        "submitted_via": "knowledge_space",
        "via_agent": "knowledge-space",
        "origin_project_id": candidate["project_id"],
        "origin_candidate_id": candidate["id"],
        "note": "Submit this payload to POST /resources; existing checks/review/publish still apply.",
    }


# ---------------- Retrieval receipts / gaps / feedback (closed loop) ----------------

FEEDBACK_SOURCES = {"human", "machine", "agent_self"}


def list_receipts(project_id: str, *, stage_key: str = "", task_id: str = "",
                  limit: int = 100) -> list[dict[str, Any]]:
    ensure_schema()
    sql = "SELECT * FROM retrieval_receipts WHERE project_id=?"
    params: list[Any] = [project_id]
    if stage_key:
        sql += " AND stage_key=?"
        params.append(stage_key)
    if task_id:
        sql += " AND task_id=?"
        params.append(task_id)
    sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(max(1, min(limit, 1000)))
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()
    for row in rows:
        row["results"] = json.loads(row.pop("results_json") or "[]")
        row["query_terms"] = json.loads(row.pop("query_terms_json") or "[]")
        row["missing_topics"] = json.loads(row.pop("missing_topics_json") or "[]")
        row["used_pages"] = json.loads(row.pop("used_pages_json") or "[]")
    return rows


def list_memory_gaps(project_id: str, *, stage_key: str = "", status: str = "open") -> list[dict[str, Any]]:
    ensure_schema()
    sql = "SELECT * FROM memory_gaps WHERE project_id=?"
    params: list[Any] = [project_id]
    if stage_key:
        sql += " AND stage_key=?"
        params.append(stage_key)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY created_at DESC, rowid DESC"
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()
    for row in rows:
        row["closed_by_pages"] = json.loads(row.pop("closed_by_pages_json") or "[]")
    return rows


def close_memory_gap(gap_id: str, *, status: str = "addressed", closed_by: list[str] | None = None,
                     note: str = "") -> dict[str, Any]:
    if status not in {"addressed", "closed", "wontfix"}:
        raise KnowledgeError("status must be addressed/closed/wontfix")
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM memory_gaps WHERE id=?", (gap_id,)).fetchone()
        if not row:
            raise NotFound(f"memory gap not found: {gap_id}")
        conn.execute(
            "UPDATE memory_gaps SET status=?,closed_by_pages_json=?,closed_at=?,detail=? WHERE id=?",
            (status, json.dumps(closed_by or [], ensure_ascii=False), _now(),
             (note or row["detail"])[:500], gap_id),
        )
        conn.commit()
        item = dict(row)
    finally:
        conn.close()
    item["status"] = status
    item["closed_by_pages"] = closed_by or []
    item["detail"] = (note or item.get("detail") or "")[:500]
    item["closed_at"] = _now()
    return item


def mark_pages_used(receipt_id: str, page_ids: list[str], *, project_id: str = "") -> dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM retrieval_receipts WHERE id=?", (receipt_id,)).fetchone()
        if not row or (project_id and row["project_id"] != project_id):
            raise NotFound(f"receipt not found: {receipt_id}")
        used = set(json.loads(row["used_pages_json"] or "[]"))
        used |= {str(p) for p in (page_ids or []) if str(p).strip()}
        conn.execute("UPDATE retrieval_receipts SET used_pages_json=? WHERE id=?",
                     (json.dumps(sorted(used), ensure_ascii=False), receipt_id))
        conn.commit()
    finally:
        conn.close()
    return {"receipt_id": receipt_id, "used_pages": sorted(used)}


def _insert_feedback(project_id: str, *, task_id: str, receipt_ids: list[str], source: str,
                     outcome: str, diagnosis: str, page_ids: list[str],
                     confidence_in_feedback: str) -> str:
    fb_id = _new_id("fb")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO memory_feedback(id,project_id,task_id,receipt_ids_json,source,outcome,"
            "confidence_in_feedback,diagnosis,page_ids_json,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (fb_id, project_id, task_id, json.dumps(receipt_ids, ensure_ascii=False), source,
             outcome, confidence_in_feedback, (diagnosis or "")[:2000],
             json.dumps(sorted(set(page_ids)), ensure_ascii=False), _now()),
        )
        for rid in receipt_ids:
            changed = conn.execute(
                "UPDATE retrieval_receipts SET feedback_id=? WHERE id=? AND project_id=? "
                "AND task_id=? AND feedback_id=''", (fb_id, rid, project_id, task_id))
            if changed.rowcount != 1:
                raise Conflict("回执不属于当前项目和任务，或已绑定反馈")
        conn.commit()
    finally:
        conn.close()
    return fb_id


def record_feedback(project_id: str, *, task_id: str, outcome: str, diagnosis: str = "",
                    receipt_ids: list[str] | None = None, page_ids: list[str] | None = None,
                    source: str = "human") -> dict[str, Any]:
    """Bind a task outcome (machine/human) to the receipts that preceded it."""
    ensure_schema()
    if source not in FEEDBACK_SOURCES:
        raise KnowledgeError(f"unknown feedback source: {source}")
    if outcome not in {"success", "failure", "partial"}:
        raise KnowledgeError("outcome must be success/failure/partial")
    if task_id:
        task = get_task(task_id)
        if task["project_id"] != project_id:
            raise KnowledgeError("task does not belong to project")
    selected = [r for r in receipt_ids or []]
    if not selected:
        conn = _connect()
        try:
            selected = [r["id"] for r in conn.execute(
                "SELECT id FROM retrieval_receipts WHERE project_id=? AND task_id=? AND feedback_id=''"
                " ORDER BY created_at", (project_id, task_id))]
        finally:
            conn.close()
    if not selected:
        return {"status": "no_receipt", "feedback_id": "", "receipt_ids": []}
    used: list[str] = [str(p) for p in (page_ids or []) if str(p).strip()]
    if not used:
        conn = _connect()
        try:
            for rid in selected:
                row = conn.execute("SELECT used_pages_json FROM retrieval_receipts WHERE id=?",
                                   (rid,)).fetchone()
                if row:
                    used += json.loads(row["used_pages_json"] or "[]")
        finally:
            conn.close()
    confidence = "low" if source == "agent_self" else "high"
    fb_id = _insert_feedback(project_id, task_id=task_id, receipt_ids=selected, source=source,
                             outcome=outcome, diagnosis=diagnosis, page_ids=used,
                             confidence_in_feedback=confidence)
    return {"status": "recorded", "feedback_id": fb_id, "receipt_ids": selected,
            "page_ids": sorted(set(used))}


def _bind_task_receipts(task: dict[str, Any]) -> dict[str, Any] | None:
    """complete_task hook: machine feedback for the receipts of this task."""
    if not task.get("task_id") and not task.get("id"):
        return None
    return record_feedback(
        task["project_id"], task_id=task["id"], outcome=task["outcome"],
        diagnosis=task.get("completion_summary") or "", source="machine",
    )


def list_feedback(project_id: str, *, task_id: str = "", source: str = "", feedback_id: str = "",
                  limit: int = 100) -> list[dict[str, Any]]:
    ensure_schema()
    sql = ("SELECT f.*, (SELECT id FROM raw_sources WHERE feedback_id=f.id) AS raw_id "
           "FROM memory_feedback f WHERE project_id=?")
    params: list[Any] = [project_id]
    if task_id:
        sql += " AND task_id=?"
        params.append(task_id)
    if feedback_id:
        sql += " AND f.id=?"
        params.append(feedback_id)
    if source:
        sql += " AND source=?"
        params.append(source)
    sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(max(1, min(limit, 1000)))
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()
    for row in rows:
        row["receipt_ids"] = json.loads(row.pop("receipt_ids_json") or "[]")
        row["page_ids"] = json.loads(row.pop("page_ids_json") or "[]")
    return rows


def page_usage(project_id: str) -> list[dict[str, Any]]:
    """Per-page retrieved/used/success/failure counts (attribution, not causality)."""
    ensure_schema()
    pages = {p["id"]: p for p in list_wiki_pages(project_id)}
    stats: dict[str, dict[str, Any]] = {}

    def bucket(pid: str) -> dict[str, Any]:
        return stats.setdefault(pid, {
            "page_id": pid, "title": (pages.get(pid) or {}).get("title", pid),
            "kind": (pages.get(pid) or {}).get("kind", ""),
            "retrieved_n": 0, "used_n": 0, "success_n": 0, "failure_n": 0,
            "last_used_at": "",
        })

    for receipt in list_receipts(project_id, limit=1000):
        for item in receipt["results"]:
            if item.get("page_id"):
                bucket(item["page_id"])["retrieved_n"] += 1
        for pid in receipt["used_pages"]:
            row = bucket(pid)
            row["used_n"] += 1
            row["last_used_at"] = max(row["last_used_at"], receipt["created_at"])
    for item in list_feedback(project_id, limit=1000):
        for pid in item["page_ids"]:
            row = bucket(pid)
            if item["outcome"] == "success":
                row["success_n"] += 1
            elif item["outcome"] == "failure":
                row["failure_n"] += 1
    for row in stats.values():
        total = row["success_n"] + row["failure_n"]
        row["failure_ratio"] = round(row["failure_n"] / total, 3) if total else 0.0
    return sorted(stats.values(), key=lambda r: (-r["failure_n"], r["title"]))


def suspect_pages(project_id: str, min_failures: int = 2, min_ratio: float = 0.5) -> list[dict[str, Any]]:
    return [row for row in page_usage(project_id)
            if row["failure_n"] >= min_failures and row["failure_ratio"] >= min_ratio]


def memory_stats(project_id: str, *, stage_key: str = "") -> dict[str, Any]:
    receipts = [r for r in list_receipts(project_id, stage_key=stage_key, limit=1000)
                if (r.get("action") or "search") == "search"]
    gaps = list_memory_gaps(project_id, stage_key=stage_key, status="open")
    feedbacks = list_feedback(project_id, limit=1000)
    pages = list_wiki_pages(project_id)
    ok = sum(1 for r in receipts if r["sufficient"])
    insufficient = sum(1 for r in receipts if not r["sufficient"])
    chains = list_chains(project_id, limit=1000)
    users = {r["actor"] for r in receipts if r["actor"]}
    return {
        "queries": len(receipts), "sufficient_ok": ok, "insufficient": insufficient,
        "hit_rate": round(ok / len(receipts), 3) if receipts else 0.0,
        "gaps_open": len(gaps), "gaps_by_type": _count_by(gaps, "gap_type"),
        "feedbacks": len(feedbacks),
        "feedback_success": sum(1 for f in feedbacks if f["outcome"] == "success"),
        "feedback_failure": sum(1 for f in feedbacks if f["outcome"] == "failure"),
        "pages": len(pages), "suspect_pages": len(suspect_pages(project_id)),
        "chains": len(chains),
        "chains_unverified": sum(1 for c in chains if c["status"] == "unverified"),
        "chains_gap": sum(1 for c in chains if c["status"] == "gap"),
        "actors": sorted(users),
    }


def _count_by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        value = row.get(key) or "unknown"
        out[value] = out.get(value, 0) + 1
    return out


# ---------------- Retrieval as reasoning: read / follow / chains ----------------

def _page_ref_maps(project_id: str):
    pages = list_wiki_pages(project_id)
    by_id = {p["id"]: p for p in pages}
    by_title = {p["title"]: p for p in pages}
    by_path = {}
    for page in pages:
        rel = page["path"]
        by_path[rel] = page
        by_path[rel[:-3] if rel.endswith(".md") else rel] = page
        by_path[rel.split("projects/", 1)[-1]] = page
    return pages, by_id, by_title, by_path


def _resolve_ref(ref: Any, by_id, by_title, by_path):
    text = str(ref or "").strip()
    if text.startswith("[[") and text.endswith("]]"):
        text = text[2:-2]
    text = text.strip()
    if text in by_id:
        return by_id[text]
    if text in by_title:
        return by_title[text]
    if text in by_path:
        return by_path[text]
    stem = text[:-3] if text.endswith(".md") else text
    if stem in by_path:
        return by_path[stem]
    return None


def page_neighbors(project_id: str, page_id: str, *, edge_types: list[str] | None = None,
                   direction: str = "out") -> list[dict[str, Any]]:
    """Out-edges of a page, and/or in-edges (who points here)."""
    ensure_schema()
    pages, by_id, by_title, by_path = _page_ref_maps(project_id)
    wanted = set(edge_types or ["extends", "supports", "related", "criticizes"])
    page = by_id.get(page_id)
    if not page:
        raise NotFound(f"page not found: {page_id}")
    out: list[dict[str, Any]] = []
    if direction in {"out", "both"}:
        for edge, targets in (page.get("edges") or {}).items():
            if edge not in wanted:
                continue
            for target in targets:
                hit = _resolve_ref(target, by_id, by_title, by_path)
                if hit:
                    out.append({"page_id": hit["id"], "title": hit["title"],
                                "revision": hit["revision"], "git_commit": hit.get("git_commit", ""),
                                "edge": edge, "direction": "out"})
    if direction in {"in", "both"}:
        for other in pages:
            for edge, targets in (other.get("edges") or {}).items():
                if edge not in wanted:
                    continue
                for target in targets:
                    hit = _resolve_ref(target, by_id, by_title, by_path)
                    if hit and hit["id"] == page_id:
                        out.append({"page_id": other["id"], "title": other["title"],
                                    "revision": other["revision"], "git_commit": other.get("git_commit", ""),
                                    "edge": edge, "direction": "in"})
    seen, unique = set(), []
    for item in out:
        key = (item["page_id"], item["edge"], item["direction"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def read_pages(project_id: str, page_ids: list[str], *, chain_id: str = "", hop: int = 0,
               note: str = "", task_id: str = "", stage_key: str = "",
               actor: str = "", via_agent: str = "", record: bool = True) -> dict[str, Any]:
    """Batch read: page body + outgoing/incoming links as traversal affordances."""
    ensure_schema()
    if task_id:
        task = get_task(task_id)
        if task["project_id"] != project_id:
            raise KnowledgeError("task does not belong to project")
        if task.get("knowledge_mode") in ("skills","auto"):
            raise KnowledgeError(
                "该任务为仅生效技能模式，Wiki 读取已关闭；请先读取当前项目的 active skills。")
    started = time.perf_counter()
    payload = []
    for page_id in page_ids or []:
        page = get_wiki_page(page_id)
        if page["project_id"] != project_id:
            raise NotFound("page not in project")
        payload.append({
            "page_id": page["id"], "revision": page["revision"], "title": page["title"], "kind": page["kind"],
            "git_commit": page.get("git_commit", ""),
            "type": page.get("wiki_type"), "stage_key": page["stage_key"],
            "path": page["path"], "body": page.get("body") or "",
            "source_refs": page.get("source_refs") or [],
            "aliases": page.get("aliases") or [],
            "neighbors": page_neighbors(project_id, page["id"], direction="both"),
        })
    latency_ms = (time.perf_counter() - started) * 1000
    receipt_id = ""
    if record:
        receipt_id = _record_receipt(
            project_id, stage_key=stage_key, task_id=task_id, session_id="",
            trigger="read", query_text="read:" + ",".join(page_ids),
            q_terms=set(), scope="stage" if stage_key else "all",
            results=[{k: p[k] for k in ("page_id", "title", "revision", "git_commit")} for p in payload],
            sufficient=None, reason="read", missing_topics=[], latency_ms=latency_ms,
            actor=actor, via_agent=via_agent, chain_id=chain_id, hop=hop,
            action="read", reasoning_note=note, decision="", tool="memory_read",
        )
    return {"pages": payload, "count": len(payload), "receipt_id": receipt_id,
            "latency_ms": round(latency_ms, 2)}


def follow_links(project_id: str, page_id: str, *, edge_types: list[str] | None = None,
                 direction: str = "out", chain_id: str = "", hop: int = 0,
                 note: str = "", task_id: str = "", stage_key: str = "",
                 actor: str = "", via_agent: str = "", record: bool = True) -> dict[str, Any]:
    """Follow typed links from a page (bridge traversal)."""
    ensure_schema()
    if task_id:
        task = get_task(task_id)
        if task["project_id"] != project_id:
            raise KnowledgeError("task does not belong to project")
        if task.get("knowledge_mode") in ("skills","auto"):
            raise KnowledgeError(
                "该任务为仅生效技能模式，Wiki 读取已关闭；请先读取当前项目的 active skills。")
    started = time.perf_counter()
    neighbors = page_neighbors(project_id, page_id, edge_types=edge_types, direction=direction)
    latency_ms = (time.perf_counter() - started) * 1000
    receipt_id = ""
    if record:
        receipt_id = _record_receipt(
            project_id, stage_key=stage_key, task_id=task_id, session_id="",
            trigger="follow", query_text=f"follow:{page_id}",
            q_terms=set(), scope="stage" if stage_key else "all",
            results=[{k: n[k] for k in ("page_id", "title", "edge", "revision", "git_commit")}
                     for n in neighbors],
            sufficient=None, reason="follow", missing_topics=[], latency_ms=latency_ms,
            actor=actor, via_agent=via_agent, chain_id=chain_id, hop=hop,
            action="follow", reasoning_note=note, decision="", tool="memory_follow",
        )
    return {"from": page_id, "neighbors": neighbors, "count": len(neighbors),
            "receipt_id": receipt_id, "latency_ms": round(latency_ms, 2)}


def start_chain(project_id: str, *, question: str, task_id: str = "",
                session_id: str = "", budget: int = 15) -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    if task_id:
        task = get_task(task_id)
        if task["project_id"] != project_id:
            raise KnowledgeError("task does not belong to project")
        if task.get("knowledge_mode") in ("skills","auto"):
            raise KnowledgeError(
                "该任务为仅生效技能模式，Wiki 检索已关闭；请先读取当前项目的 active skills。")
    chain_id = _new_id("rc")
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO retrieval_chains(id,project_id,task_id,session_id,question,status,"
            "steps,reads,budget,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (chain_id, project_id, task_id, session_id, (question or "")[:500],
             "open", 0, 0, int(budget), _now()),
        )
        conn.commit()
    finally:
        conn.close()
    return {"chain_id": chain_id, "question": question, "budget": budget, "status": "open"}


def _chain_counts(chain_id: str) -> tuple[int, int]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN action='read' THEN 1 ELSE 0 END)"
            " FROM retrieval_receipts WHERE chain_id=?", (chain_id,)).fetchone()
    finally:
        conn.close()
    return int(row[0] or 0), int(row[1] or 0)


def finish_chain(chain_id: str, *, decision: str = "sufficient", note: str = "") -> dict[str, Any]:
    """Close a reasoning chain; enforce 'read at least once before answering'."""
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM retrieval_chains WHERE id=?", (chain_id,)).fetchone()
        if not row:
            raise NotFound(f"chain not found: {chain_id}")
        steps, reads = _chain_counts(chain_id)
        status = decision
        extra = note
        if decision == "sufficient" and reads == 0:
            status = "unverified"
            extra = (note + " " if note else "") + "answered without any memory_read"
        conn.execute(
            "UPDATE retrieval_chains SET status=?,steps=?,reads=?,note=?,finished_at=? WHERE id=?",
            (status, steps, reads, extra[:2000], _now(), chain_id),
        )
        conn.commit()
        out = dict(row)
    finally:
        conn.close()
    out.update({"status": status, "steps": steps, "reads": reads,
                "note": extra[:2000], "finished_at": _now()})
    return out


def list_chains(project_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM retrieval_chains WHERE project_id=?"
            " ORDER BY created_at DESC, rowid DESC LIMIT ?", (project_id, max(1, limit)))]
    finally:
        conn.close()
    return rows


def chain_steps(chain_id: str) -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM retrieval_receipts WHERE chain_id=? ORDER BY created_at, rowid",
            (chain_id,))]
    finally:
        conn.close()
    for row in rows:
        row["results"] = json.loads(row.pop("results_json") or "[]")
        row["missing_topics"] = json.loads(row.pop("missing_topics_json") or "[]")
        row["query_terms"] = json.loads(row.pop("query_terms_json") or "[]")
        row["used_pages"] = json.loads(row.pop("used_pages_json") or "[]")
    return rows


# ---------------- Error Book (LLM-Wiki self-correction) ----------------

ERROR_TAXONOMY: dict[str, dict[str, Any]] = {
    "dangling_typed_edge": {
        "category": "dangling_link", "auto_fixable": True,
        "root_cause": "写页时没有先检查链接目标是否存在",
        "constraint": "生成 typed edge 前必须先确认目标页存在；不确定就不要连边。",
        "verify": "重新校验该页所有 edge 目标都能解析到现存页面。",
    },
    "dead_link": {
        "category": "dangling_link", "auto_fixable": False,
        "root_cause": "正文里写了指向不存在页面的 wikilink",
        "constraint": "正文只能链接 index 中已存在的页面；新页先建再链。",
        "verify": "重新校验正文 wikilink 的目标都能解析。",
    },
    "missing_file": {
        "category": "incomplete_page", "auto_fixable": False,
        "root_cause": "数据库里有页面记录但工作区文件丢失",
        "constraint": "页面文件与索引必须同一次写入提交。",
        "verify": "重新检查每个页面记录对应的文件都存在。",
    },
    "untyped_page": {
        "category": "incomplete_page", "auto_fixable": False,
        "root_cause": "页面缺 type，无法参与结构化检索",
        "constraint": "每页必须给 type；不确定用 synthesis。",
        "verify": "检查每页 frontmatter 有 type。",
    },
    "missing_up": {
        "category": "incomplete_page", "auto_fixable": False,
        "root_cause": "页面没有父链接，遍历时找不到上级",
        "constraint": "每页必须给 up（默认指向项目索引）。",
        "verify": "检查每页 frontmatter 有 up。",
    },
    "missing_source": {
        "category": "unsupported_fact", "auto_fixable": False,
        "root_cause": "页面正文没有引用任何 Raw 证据",
        "constraint": "每页至少引用一条真实 Raw；没有证据就标 needs_human。",
        "verify": "检查每页 source_refs 非空且指向真实 Raw。",
    },
    "policy_missing_authority_ref": {
        "category": "malformed_reference", "auto_fixable": False,
        "root_cause": "规范页没有写授权来源",
        "constraint": "policy 页必须填 authority_ref。",
        "verify": "检查 policy 页 authority_ref 非空。",
    },
    "analysis_missing_derived_from": {
        "category": "malformed_reference", "auto_fixable": False,
        "root_cause": "分析页没有标它综合了哪些页",
        "constraint": "analysis 页给 derived_from；没有就写 needs_human。",
        "verify": "检查 analysis 页 derived_from 非空。",
    },
    "analysis_missing_section": {
        "category": "incomplete_page", "auto_fixable": False,
        "root_cause": "分析页缺少固定章节",
        "constraint": "analysis 建议包含 Question/Context/Analysis/Conclusion。",
        "verify": "检查分析页章节齐全。",
    },
    "decision_missing_decided_at": {
        "category": "malformed_reference", "auto_fixable": False,
        "root_cause": "决策页没有决策时间",
        "constraint": "decision 页必须给 decided_at。",
        "verify": "检查 decision 页 decided_at 非空。",
    },
    "decision_missing_section": {
        "category": "incomplete_page", "auto_fixable": False,
        "root_cause": "决策页缺少固定章节",
        "constraint": "decision 建议包含 Decision/Options considered/Rejected alternatives。",
        "verify": "检查决策页章节齐全。",
    },
    "missing_index": {
        "category": "index_inconsistency", "auto_fixable": True,
        "root_cause": "索引文件缺失，Agent 无法浏览",
        "constraint": "写入页面后必须重建 index.md。",
        "verify": "检查 wiki/index.md 存在且包含全部页面。",
    },
    "missing_log": {
        "category": "index_inconsistency", "auto_fixable": True,
        "root_cause": "变更日志缺失，无法追溯",
        "constraint": "每次写操作后必须追加 log.md。",
        "verify": "检查 wiki/log.md 存在。",
    },
    "authority_conflict": {
        "category": "cross_page_contradiction", "auto_fixable": False,
        "root_cause": "同一主题下不同 authority 的页面并存",
        "constraint": "同主题只保留一个 authority 的权威页，其余标 superseded。",
        "verify": "检查同主题页面的 authority 是否唯一。",
    },
}


def _error_fingerprint(issue: dict[str, Any]) -> str:
    subject = issue.get("path") or issue.get("topic") or "project"
    detail = issue.get("detail") or issue.get("section") or ""
    return f"{issue['kind']}|{subject}|{detail}".lower()


def _error_entry(issue: dict[str, Any]) -> dict[str, Any] | None:
    spec = ERROR_TAXONOMY.get(issue.get("kind") or "")
    if not spec:
        return None
    return {
        "fingerprint": _error_fingerprint(issue),
        "category": spec["category"],
        "phenomenon": f"{issue['kind']} @ {issue.get('path') or issue.get('topic')}"
                      + (f" ({issue['detail']})" if issue.get("detail") else ""),
        "root_cause": spec["root_cause"],
        "constraint_rule": spec["constraint"],
        "verify_method": spec["verify"],
        "auto_fixable": 1 if spec["auto_fixable"] else 0,
        "affected": json.dumps([issue.get("path") or issue.get("topic") or ""],
                               ensure_ascii=False),
        "severity": issue.get("severity") or "warning",
    }


def error_book_list(project_id: str, *, status: str = "open") -> list[dict[str, Any]]:
    ensure_schema()
    sql = "SELECT * FROM error_book WHERE project_id=?"
    params: list[Any] = [project_id]
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY last_seen DESC, rowid DESC"
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()
    for row in rows:
        row["affected"] = json.loads(row.pop("affected_json") or "[]")
    return rows


def _write_error_book_yaml(project_id: str) -> None:
    entries = error_book_list(project_id, status="")
    root = _space_root(project_id) / "wiki"
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "project_id": project_id,
        "updated_at": _now(),
        "entries": [{
            "fingerprint": e["fingerprint"], "category": e["category"],
            "phenomenon": e["phenomenon"], "root_cause": e["root_cause"],
            "constraint_rule": e["constraint_rule"], "verify_method": e["verify_method"],
            "status": e["status"], "occurrences": e["occurrences"],
            "affected": e["affected"], "auto_fixable": bool(e["auto_fixable"]),
            "first_seen": e["first_seen"], "last_seen": e["last_seen"],
        } for e in entries],
    }
    (root / "error_book.yaml").write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")


def error_book_scan(project_id: str, *, note: str = "") -> dict[str, Any]:
    """Discover -> attribute: map lint issues into persistent error-book entries."""
    ensure_schema()
    result = lint(project_id)
    current: dict[str, dict[str, Any]] = {}
    for issue in result["issues"]:
        entry = _error_entry(issue)
        if entry:
            current[entry["fingerprint"]] = entry
    conn = _connect()
    opened, bumped, closed = [], [], []
    try:
        rows = conn.execute("SELECT * FROM error_book WHERE project_id=? AND status='open'",
                            (project_id,)).fetchall()
        existing = {r["fingerprint"]: r for r in rows}
        for fp, entry in current.items():
            if fp in existing:
                conn.execute(
                    "UPDATE error_book SET occurrences=occurrences+1,last_seen=?,affected_json=? WHERE id=?",
                    (_now(), entry["affected"], existing[fp]["id"]))
                bumped.append(fp)
            else:
                conn.execute(
                    "INSERT INTO error_book(id,project_id,fingerprint,category,phenomenon,"
                    "root_cause,constraint_rule,verify_method,status,occurrences,affected_json,"
                    "auto_fixable,severity,first_seen,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (_new_id("err"), project_id, fp, entry["category"], entry["phenomenon"],
                     entry["root_cause"], entry["constraint_rule"], entry["verify_method"],
                     "open", 1, entry["affected"], entry["auto_fixable"],
                     entry["severity"], _now(), _now()))
                opened.append(fp)
        for fp, row in existing.items():
            if fp not in current:
                conn.execute("UPDATE error_book SET status='closed',closed_at=?,last_seen=? WHERE id=?",
                             (_now(), _now(), row["id"]))
                closed.append(fp)
        conn.commit()
    finally:
        conn.close()
    _write_error_book_yaml(project_id)
    open_entries = error_book_list(project_id)
    return {"project_id": project_id, "scan_status": result["status"],
            "opened": len(opened), "bumped": len(bumped), "closed": len(closed),
            "open_entries": open_entries, "closed_fingerprints": closed,
            "counts": result["counts"]}


def error_book_constraints(project_id: str) -> list[str]:
    """Inject stage: constraint rules from open entries (deduped)."""
    rules: list[str] = []
    for entry in error_book_list(project_id):
        rule = entry.get("constraint_rule")
        if rule and rule not in rules:
            rules.append(rule)
    return rules


def error_book_autofix(project_id: str) -> dict[str, Any]:
    """Layer 1 repair: deterministic fixes (dangling typed edges, index/log)."""
    ensure_schema()
    actions: list[str] = []
    for entry in error_book_list(project_id):
        if not entry["auto_fixable"]:
            continue
        if entry["category"] == "dangling_link" and entry["fingerprint"].startswith("dangling_typed_edge|"):
            path = entry["fingerprint"].split("|")[1]
            detail = entry["fingerprint"].split("|")[2] if entry["fingerprint"].count("|") >= 2 else ""
            page = next((p for p in list_wiki_pages(project_id) if p["path"] == path), None)
            if not page:
                continue
            edge_key, _, target = detail.partition("->")
            edges = dict(page.get("edges") or {})
            targets = [t for t in edges.get(edge_key, []) if str(t).strip() != target]
            if len(targets) == len(edges.get(edge_key, [])):
                continue
            edges[edge_key] = targets
            update_wiki_page(page["id"], base_revision=page["revision"], edges=edges, actor="error-book",
                             via_agent="error_book_autofix")
            actions.append(f"drop dangling edge {edge_key}->{target} on {path}")
    # index / log 结构修复：按错误账本条目修，而不是按"现在文件在不在"
    # （扫描时 migrate 可能已经把文件补回来，这里要以条目为准再重建一次）。
    root = _space_root(project_id) / "wiki"
    root.mkdir(parents=True, exist_ok=True)
    wants_index = any(e["fingerprint"].startswith("missing_index|")
                      for e in error_book_list(project_id))
    wants_log = any(e["fingerprint"].startswith("missing_log|")
                    for e in error_book_list(project_id))
    if wants_index or not (root / "index.md").exists():
        _refresh_index(project_id)
        actions.append("rebuild wiki/index.md")
    if wants_log or not (root / "log.md").exists():
        (root / "log.md").write_text("# Wiki Log\n\n", encoding="utf-8")
        actions.append("create wiki/log.md")
    rescan = error_book_scan(project_id)
    if actions:
        record_activity(project_id, actor="error-book", action="error.autofix",
                        subject_type="error_book", detail="; ".join(actions)[:500])
    return {"project_id": project_id, "actions": actions, "fixed": len(actions),
            "scan": {"opened": rescan["opened"], "closed": rescan["closed"],
                     "open": len(rescan["open_entries"])}}


# ---------------- P3: common information space ----------------

def glossary_add(project_id: str, term: str, definition: str, *, owner: str = "",
                 source_page_id: str = "", actor: str = "") -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    term = (term or "").strip()
    if not term:
        raise KnowledgeError("term is required")
    now = _now()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM glossary_terms WHERE project_id=? AND term=?",
                           (project_id, term)).fetchone()
        if row:
            conn.execute("UPDATE glossary_terms SET definition=?,owner=?,source_page_id=?,"
                         "updated_at=? WHERE id=?",
                         ((definition or "").strip(), owner, source_page_id, now, row["id"]))
            term_id = row["id"]
        else:
            term_id = _new_id("term")
            conn.execute("INSERT INTO glossary_terms(id,project_id,term,definition,owner,"
                         "source_page_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                         (term_id, project_id, term, (definition or "").strip(), owner,
                          source_page_id, now, now))
        conn.commit()
    finally:
        conn.close()
    record_activity(project_id, actor=actor or owner, action="glossary.update",
                    subject_type="term", subject_id=term_id, detail=term)
    return next(t for t in glossary_list(project_id) if t["id"] == term_id)


def glossary_list(project_id: str) -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM glossary_terms WHERE project_id=? ORDER BY term", (project_id,))]
    finally:
        conn.close()


def question_add(project_id: str, question: str, *, context: str = "",
                 owner: str = "", actor: str = "") -> dict[str, Any]:
    ensure_schema()
    get_project(project_id)
    if not (question or "").strip():
        raise KnowledgeError("question is required")
    qid = _new_id("q")
    now = _now()
    conn = _connect()
    try:
        conn.execute("INSERT INTO team_questions(id,project_id,question,context,status,owner,"
                     "resolved_by_page,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (qid, project_id, question.strip(), (context or "")[:1000], "open",
                      owner, "", now, now))
        conn.commit()
    finally:
        conn.close()
    record_activity(project_id, actor=actor or owner, action="question.open",
                    subject_type="question", subject_id=qid, detail=question[:200])
    return next(q for q in list_questions(project_id) if q["id"] == qid)


def list_questions(project_id: str, status: str = "open") -> list[dict[str, Any]]:
    ensure_schema()
    sql, params = "SELECT * FROM team_questions WHERE project_id=?", [project_id]
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY created_at DESC, rowid DESC"
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def resolve_question(question_id: str, *, page_id: str = "", note: str = "",
                     actor: str = "") -> dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM team_questions WHERE id=?", (question_id,)).fetchone()
        if not row:
            raise NotFound(f"question not found: {question_id}")
        conn.execute("UPDATE team_questions SET status='resolved',resolved_by_page=?,"
                     "context=?,updated_at=? WHERE id=?",
                     (page_id, (note or row["context"])[:1000], _now(), question_id))
        conn.commit()
        out = dict(row)
    finally:
        conn.close()
    out.update({"status": "resolved", "resolved_by_page": page_id, "updated_at": _now()})
    record_activity(out["project_id"], actor=actor, action="question.resolve",
                    subject_type="question", subject_id=question_id,
                    detail=out["question"][:200])
    return out


def decisions(project_id: str) -> list[dict[str, Any]]:
    return [{"id": p["id"], "title": p["title"], "stage_key": p["stage_key"],
             "decided_at": p.get("decided_at") or "", "status": p["status"],
             "owner": p.get("owner") or ""}
            for p in list_wiki_pages(project_id) if p["kind"] == "decision"]


def contested(project_id: str) -> list[dict[str, Any]]:
    return [i for i in lint(project_id)["issues"] if i["kind"] == "authority_conflict"]


def set_member_expertise(username: str, tags: list[str], *, actor: str = "") -> dict[str, Any]:
    ensure_schema()
    if actor and role_of(actor) != "admin" and actor != username:
        raise Forbidden("only admin or the member can change expertise")
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM team_members WHERE username=?", (username,)).fetchone()
        if not row:
            raise NotFound(f"member not found: {username}")
        conn.execute("UPDATE team_members SET expertise_json=?,updated_at=? WHERE username=?",
                     (json.dumps(sorted(set(tags)), ensure_ascii=False), _now(), username))
        conn.commit()
        out = dict(row)
    finally:
        conn.close()
    out["expertise"] = sorted(set(tags))
    return out


def directory(project_id: str) -> list[dict[str, Any]]:
    pages = list_wiki_pages(project_id)
    owned: dict[str, int] = {}
    for page in pages:
        owner = page.get("owner") or ""
        if owner:
            owned[owner] = owned.get(owner, 0) + 1
    members = list_members()
    out = []
    for member in members:
        out.append({
            "username": member["username"], "display_name": member["display_name"],
            "role": member["role"],
            "expertise": json.loads(member.get("expertise_json") or "[]"),
            "owned_pages": owned.get(member["username"], 0),
        })
    return out


def team_home(project_id: str) -> dict[str, Any]:
    ensure_schema()
    project = get_project(project_id)
    pages = list_wiki_pages(project_id)
    drafts = [p for p in pages if p["status"] == "draft"]
    reviewed = [p for p in pages if p["status"] == "reviewed"]
    questions = list_questions(project_id)
    gaps = list_memory_gaps(project_id)
    errors = error_book_list(project_id)
    dec = decisions(project_id)
    conflicts = contested(project_id)
    next_actions = []
    if drafts:
        next_actions.append(f"审阅 {len(drafts)} 个草稿")
    if questions:
        next_actions.append(f"回答/关闭 {len(questions)} 个开放问题")
    if gaps:
        next_actions.append(f"补 {len(gaps)} 个记忆缺口")
    if conflicts:
        next_actions.append(f"解决 {len(conflicts)} 个权威冲突")
    if errors:
        next_actions.append(f"处理 {len(errors)} 条错误账本")
    return {
        "project": {"id": project["project"]["id"], "name": project["project"]["name"],
                    "owner": project["project"]["owner"]},
        "counts": {"pages": len(pages), "drafts": len(drafts), "reviewed": len(reviewed),
                   "questions": len(questions), "gaps": len(gaps), "errors": len(errors),
                   "decisions": len(dec), "contested": len(conflicts),
                   "glossary": len(glossary_list(project_id))},
        "open_questions": questions[:10],
        "draft_pages": [{"id": p["id"], "title": p["title"], "stage_key": p["stage_key"],
                         "owner": p.get("owner") or ""} for p in drafts[:10]],
        "decisions": dec[:10],
        "contested": conflicts[:5],
        "glossary": glossary_list(project_id)[:10],
        "directory": directory(project_id),
        "recent_activity": list_activity(project_id, limit=10),
        "next_actions": next_actions,
    }


def handoff_packet(project_id: str) -> str:
    home = team_home(project_id)
    project = home["project"]
    lines = [f"# 交接包 · {project['name']}", "",
             f"- 项目：{project['id']}（负责人 {project['owner']}）",
             "", "## 当前状态", ""]
    counts = home["counts"]
    lines += [f"- 页面 {counts['pages']}（草稿 {counts['drafts']} / 已审 {counts['reviewed']}）",
              f"- 开放问题 {counts['questions']} · 缺口 {counts['gaps']} · 错误 {counts['errors']}"
              f" · 争议 {counts['contested']}",
              "", "## 下一步", ""]
    lines += [f"- {a}" for a in home["next_actions"]] or ["- 无"]
    lines += ["", "## 最近活动（who / via which agent）", ""]
    lines += [f"- {a['created_at'][:19]} · {a['actor']} via {a['via_agent'] or '-'} · "
              f"{a['action']} · {a['detail']}" for a in home["recent_activity"]] or ["- 无"]
    lines += ["", "## 开放问题", ""]
    lines += [f"- {q['question']}（{q['owner'] or '未指派'}）" for q in home["open_questions"]] or ["- 无"]
    lines += ["", "## 待审草稿", ""]
    lines += [f"- {p['title']}（owner {p['owner'] or '-'}）"
              for p in home["draft_pages"]] or ["- 无"]
    lines += ["", "## 决策", ""]
    lines += [f"- {d['title']}（{d['decided_at'] or '未记时间'}）" for d in home["decisions"]] or ["- 无"]
    lines += ["", "## 争议", ""]
    lines += [f"- {c.get('topic')}：{'、'.join(c.get('paths') or [])}" for c in home["contested"]] or ["- 无"]
    lines += ["", "## 术语表", ""]
    lines += [f"- {t['term']}：{t['definition']}" for t in home["glossary"]] or ["- 无"]
    lines += ["", "## 谁负责什么", ""]
    for member in home["directory"]:
        tags = "、".join(member["expertise"]) or "未填专长"
        lines.append(f"- {member['display_name']}（{member['role']}）：{tags}，"
                     f"拥有 {member['owned_pages']} 页")
    return "\n".join(lines)


# ---------------- P4: templates, lineage, agent overlays ----------------

def create_template(name: str, *, kind: str = "base",
                    schema_docs: list[str] | None = None, actor: str = "") -> dict[str, Any]:
    ensure_schema()
    if not (name or "").strip():
        raise KnowledgeError("template name is required")
    config = {
        # 项目不再按阶段划分：模板只约定要带哪些 schema 文档。
        "schema_docs": schema_docs or [],
    }
    tpl_id = _new_id("tpl")
    conn = _connect()
    try:
        conn.execute("INSERT INTO project_templates(id,name,kind,config_json,version,"
                     "created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                     (tpl_id, name.strip(), kind, json.dumps(config, ensure_ascii=False),
                      1, _now(), _now()))
        conn.commit()
    finally:
        conn.close()
    return get_template(tpl_id)


def get_template(template_id: str) -> dict[str, Any]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM project_templates WHERE id=?", (template_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise NotFound(f"template not found: {template_id}")
    out = dict(row)
    out["config"] = json.loads(out.pop("config_json") or "{}")
    return out


def list_templates() -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM project_templates ORDER BY created_at DESC, rowid DESC")]
    finally:
        conn.close()
    for row in rows:
        row["config"] = json.loads(row.pop("config_json") or "{}")
    return rows


def create_project_from_template(template_id: str, name: str, owner: str, *, protected: bool = False,
                                 description: str = "", tier: str = "variant",
                                 actor: str = "") -> dict[str, Any]:
    ensure_schema()
    template = get_template(template_id)
    created = create_project(name, owner, description, protected=protected)
    project_id = created["project"]["id"]
    conn = _connect()
    try:
        conn.execute("INSERT INTO project_lineage(project_id,template_id,tier,created_at)"
                     " VALUES(?,?,?,?)", (project_id, template_id, tier, _now()))
        conn.commit()
    finally:
        conn.close()
    record_activity(project_id, actor=actor or owner, action="project.from_template",
                    subject_type="project", subject_id=project_id,
                    detail=f"tier={tier}; template={template['name']}")
    return get_project(project_id)


def project_lineage(project_id: str) -> dict[str, Any] | None:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM project_lineage WHERE project_id=?",
                           (project_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def sync_template(project_id: str, *, actor: str = "") -> dict[str, Any]:
    """把模板同步到项目。

    项目不再按阶段划分，模板里也就没有阶段定义可同步；现在只确认血缘还在，
    并把「无变化」如实报出来（保留入口，是为了已有调用方不 404）。
    """
    ensure_schema()
    lineage = project_lineage(project_id)
    if not lineage:
        raise KnowledgeError("project has no template lineage")
    template = get_template(lineage["template_id"])
    actions: list[str] = []
    record_activity(project_id, actor=actor, action="template.sync",
                    subject_type="template", subject_id=template["id"],
                    detail="项目不按阶段划分，无需同步")
    return {"project_id": project_id, "template_id": template["id"],
            "template": template["name"], "actions": actions, "changed": len(actions)}


def set_agent_overlay(project_id: str, agent: str, *, role: str = "", notes: str = "",
                      actor: str = "") -> dict[str, Any]:
    ensure_schema()
    if actor and role_of(actor) != "admin":
        raise Forbidden("only admin can set agent overlays")
    agent = (agent or "").strip()
    if not agent:
        raise KnowledgeError("agent is required")
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM agent_overlays WHERE project_id=? AND agent=?",
                           (project_id, agent)).fetchone()
        if row:
            conn.execute("UPDATE agent_overlays SET role=?,notes=?,updated_at=? WHERE id=?",
                         (role, (notes or "")[:1000], _now(), row["id"]))
            overlay_id = row["id"]
        else:
            overlay_id = _new_id("ov")
            conn.execute("INSERT INTO agent_overlays(id,project_id,agent,role,notes,"
                         "created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                         (overlay_id, project_id, agent, role, (notes or "")[:1000],
                          _now(), _now()))
        conn.commit()
    finally:
        conn.close()
    return next(o for o in list_agent_overlays(project_id) if o["id"] == overlay_id)


def list_agent_overlays(project_id: str) -> list[dict[str, Any]]:
    ensure_schema()
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM agent_overlays WHERE project_id=? ORDER BY agent", (project_id,))]
    finally:
        conn.close()
