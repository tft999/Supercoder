# 02 现状架构盘点

[产品业务模型](01-business-model.md) · **现状架构盘点** · [目标领域模型](03-domain-model.md) · [资源治理模型](04-governance.md) · [运行与演化模型](05-runtime-evolution.md) · [数据兼容与迁移方案](06-migration.md) · [UI 信息架构](07-ui-architecture.md)

> 2026-12-23 · 设计草案 v1 · 本机只读快照与源码对照

## 样本与证据范围

[启动器](../../run.py) 的默认团队目录是 `.runtime/team`。本次只读检查其中的 `platform.db`，文件大小 1,486,848 字节。读取时目录中未见 WAL 文件。未启动服务、未调用初始化或迁移函数，未抽取正文、用户名或凭据。此样本不代表线上部署、实训库、备份或向量缓存。

SQLite 以 `mode=ro&immutable=1` 打开静态样本并启用 `query_only`。`quick_check` 返回 `ok`，`foreign_key_check` 返回 0 行。后者只覆盖声明的外键。另查 `kb_teams` 缺少对应空间的记录为 0，`kb_context_books` 缺失环境或知识库的记录为 0。附录列出全部 108 张非 SQLite 内部表。

| 实测对象 | 规模 | 可以推断和不能推断的事 |
|---|---|---|
| 空间与成员 | 2 个人、1 共享，3 条成员关系均为 lead | 样本不能验证 viewer 或跨空间权限 |
| 环境 | 3 个上下文、1 份仓库详情、3 条选库记录 | 不能要求每个环境都有仓库 |
| 历史项目 | 4 个，均为 ai_capability / team_v1，11 个任务、7 条 share_members | 不能按 1 个共享空间自动接收全部项目 |
| 两套能力目录 | desk_skills 1 条、版本 1 条；market_skills 4 条、版本 6 条 | 目录来源不同，不能直接合计成 5 个去重后的资源 |
| 演化与反馈 | skill_evidence 10 条、skill_validation_runs 7 条、desk_feedback 1 条 | 行数衡量记录量，无法据此推导成功率 |

### 源码与库的差异

[db.init_db](../../src/db.py) 调用 [knowledge_schema.migrate](../../src/knowledge_schema.py) 和 [library.migrate](../../src/library.py)。后者串接工作台各模块。启动应用可能改变旧库，因此复核基线时不能直接启动服务。

| 当前源码的定义 | 样本状态 | 影响 |
|---|---|---|
| [space_ipd.migrate](../../src/space_ipd.py) 的 space_ipd、space_ipd_history、space_phase_picks、space_context_link、space_reviews | 5 张均不存在 | 无法从此库测量 IPD 历史、归档或多人项目迁移效果 |
| [assistants.migrate](../../src/assistants.py) 的 space_cap_refs、space_assistants、space_wiki_profile、desk_assistant_defaults、assistant_pins、assistant_events | 6 张均不存在 | 不以空表解释历史绑定，需另备含固定依赖的测试库 |
| [team_skills.migrate](../../src/team_skills.py) 的 desk_skills.resource_kind | 列不存在 | 源码对空类型回填 skill，读取旧库时先检查列 |
| [device_pairing](../../src/device_pairing.py) 的 device_pairings | 不存在 | 独立初始化路径，不据此认定团队库损坏 |
| [embedding](../../src/embedding.py) 与 [resource_discovery](../../src/resource_discovery.py) 的 vectors、descriptions | 主库无此表 | 向量存储单独核对，不在主库补表 |

## 从入口追踪到存储

以下为当前源码声明的关键接口。是否在特定部署可用仍取决于初始化、角色和功能开关。路由注册见 [app.py](../../src/app.py)。

| 操作与界面 | API 与处理模块 | 权威数据和约束 |
|---|---|---|
| [工作台](../../web/Desk.tsx) 切换范围 | GET `/desk` → [library.overview / visible](../../src/library.py) | kb_spaces 与 kb_teams 复用 ID，kb_members、kb_grants 和 kb_grant_details 决定访问 |
| [环境](../../web/Projects.tsx) 关联仓库 | POST `/desk/spaces/{team}/work-environment` → [connect](../../src/space_ipd.py) | kb_contexts 属于用户；space_context_link 以 context 为主键 |
| [IPD](../../web/SpaceProject.tsx) 保存与推荐 | POST `/desk/spaces/{team}/ipd`、`/ipd/picks`（同一空间前缀） | space_ipd 以 team 为主键；阶段推荐按 team、phase、resource 去重 |
| [项目复盘](../../web/SpaceReview.tsx) | GET / POST `/desk/spaces/{team}/review` → [read / change](../../src/space_review.py) | 复盘键为 team、number。归档写快照，可选写 kb_items，删除该团队环境关联 |
| [团队能力](../../web/TeamSkills.tsx) 创建与发布 | POST `/desk/skills/create/{team}`、`/desk/skills/{sid}/action` → [create / act](../../src/team_skills.py) | desk_skills.current、listed 分别指空间和市场版本；正文在 desk_skill_versions |
| [市场](../../web/ResourceMarket.tsx) 检索与审核 | POST `/desk/resources/search` → [search](../../src/resource_discovery.py)；POST `/desk/market/review/{rid}` → [decide](../../src/market_review.py) | 库目录 kb_listings 与能力版本分开查询。审核记录 market_reviews，禁用记录 market_blocks |
| 申请知识库权限 | POST `/desk/catalog/{key}/request` → [library_catalog](../../src/library_catalog.py) | kb_access_requests 记录请求，申请本身不给读权 |
| [助手](../../web/Assistants.tsx) 与本地运行 | POST `/desk/assistants/space/{team}`、`/desk/assistants/default`、`/desk/assistants/runtime` → [configure / default / runtime](../../src/assistants.py) | 空间推荐、个人默认和发布依赖分别保存。用户启用键是 username、skill，project 字段指 kb_contexts.id |
| 旧项目任务与知识 | `/projects/{project_id}/tasks` → [knowledge_api](../../src/knowledge_api.py) → [project_knowledge](../../src/project_knowledge.py) | projects、project_tasks、task_events、project_knowledge_spaces 与 share_members。访问入口有 [sharing.guard](../../src/sharing.py) |
| [历史技能空间](../../web/Spaces.tsx) | `/skills/{sid}/space`、`/projects/{project_id}/market/{vid}/bind` → [market_api](../../src/market_api.py) → [skill_market](../../src/skill_market.py) | market_versions.id 和 number 有别；market_bindings 关联项目和候选，task_skill_pins 固定 candidate_id |

## 两条不能直接合并的链路

```mermaid
flowchart LR
  A[共享空间] --> B[工作台资源版本]
  B --> C[市场上架审核]
  B --> D[用户启用和环境绑定]
  D --> E[DSH 会话]
  F[历史项目] --> G[任务事件与候选]
  G --> H[历史市场版本]
  H --> I[项目绑定和任务固定]
  I --> J[交付证据与验证]
```

1. 工作台通过 [DSH 插件](../../dsh/team-project/knowledge.mjs) 和 [Harness 适配器](../../mcp_server/harness_knowledge.py) 的 `run` 获取本轮选择。后端根据环境和依赖状态返回可用定义，不以客户端缓存作授权依据。
2. 历史任务由 [task_digest](../../src/task_digest.py) 处理提案，[wiki_skill_loop.validate](../../src/wiki_skill_loop.py) 处理验证。新目录必须能追溯原始候选和验证记录，避免把历史项目绑定误读为用户开启某个 Skill。

## 复核方法

在停写、无未合并 WAL 的独立副本上以只读连接执行以下查询。先检查结构，缺表与存在但零行分别报告。运行中的库应先按 SQLite 一致性备份流程取得副本。

```sql
PRAGMA query_only = ON;
PRAGMA quick_check;
PRAGMA foreign_key_check;
SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*' ORDER BY name;
PRAGMA table_info(desk_skills);
SELECT kind, count(*) FROM kb_spaces GROUP BY kind;
SELECT project_type, process_template, count(*) FROM projects GROUP BY 1,2;
SELECT count(*) FROM kb_context_books b
LEFT JOIN kb_contexts e ON e.id=b.context
LEFT JOIN kb_libraries l ON l.id=b.library
WHERE e.id IS NULL OR l.id IS NULL;
```

## 附录 · 样本表清单

按表名排序。主键按 SQLite 声明顺序列出，空缺表示没有显式主键，仍可能有唯一索引。行数仅供迁移前对账。

| 表 | 行数 | 主键 |
|---|---:|---|
| `agent_overlays` | 0 | id |
| `api_tokens` | 37 | id |
| `delivery_sources` | 0 | task_id, version_id, kind |
| `desk_audit` | 0 | — |
| `desk_feedback` | 1 | id |
| `desk_limits` | 1 | id |
| `desk_skill_choices` | 1 | username, skill |
| `desk_skill_events` | 2 | — |
| `desk_skill_updates` | 0 | username, skill |
| `desk_skill_versions` | 1 | skill, version |
| `desk_skills` | 1 | id |
| `desk_usage` | 0 | day, model |
| `digest_runs` | 0 | id |
| `disabled_accounts` | 0 | username |
| `error_book` | 0 | id |
| `feedback_steps` | 0 | — |
| `glossary_terms` | 0 | id |
| `kb_access_requests` | 0 | id |
| `kb_clients` | 0 | username, client |
| `kb_context_books` | 3 | context, library |
| `kb_contexts` | 3 | id |
| `kb_contributions` | 0 | original, target |
| `kb_drafts` | 0 | id |
| `kb_evidence` | 0 | item, version |
| `kb_generated` | 0 | item |
| `kb_grant_details` | 0 | library, team |
| `kb_grants` | 0 | library, team |
| `kb_history` | 0 | item, version |
| `kb_items` | 1 | id |
| `kb_jobs` | 1 | library, kind |
| `kb_libraries` | 3 | id |
| `kb_listing_stars` | 0 | username, listing |
| `kb_listings` | 0 | id |
| `kb_members` | 3 | team, username |
| `kb_metadata` | 1 | item |
| `kb_options` | 1 | library |
| `kb_originals` | 0 | item |
| `kb_passages` | 1 | item, offset |
| `kb_project_details` | 1 | context |
| `kb_recommendations` | 0 | team, repository, library |
| `kb_requests` | 0 | id |
| `kb_spaces` | 3 | id |
| `kb_stars` | 0 | username, item |
| `kb_teams` | 3 | id |
| `kb_tool_settings` | 0 | context |
| `knowledge_candidates` | 11 | id |
| `learning_jobs` | 2 | task_id |
| `learning_settings` | 2 | project_id |
| `lint_runs` | 1 | id |
| `market_batches` | 4 | id |
| `market_bindings` | 10 | candidate_id |
| `market_blocks` | 0 | kind, resource |
| `market_citations` | 6 | page_id, revision, version_id, kind |
| `market_references` | 6 | project_id, version_id, kind |
| `market_reviews` | 0 | id |
| `market_revocations` | 0 | version_id |
| `market_rules` | 0 | project_id, revision |
| `market_skills` | 4 | id |
| `market_submissions` | 7 | candidate_id |
| `market_versions` | 6 | id |
| `market_wiki` | 6 | skill_id, revision |
| `memory_feedback` | 0 | id |
| `memory_gaps` | 0 | id |
| `project_knowledge_spaces` | 4 | id |
| `project_learning_policy` | 2 | project_id |
| `project_lineage` | 0 | project_id |
| `project_tasks` | 11 | id |
| `project_templates` | 0 | id |
| `projects` | 4 | id |
| `quality_checks` | 0 | item |
| `raw_sources` | 110 | id |
| `retrieval_chains` | 0 | id |
| `retrieval_receipts` | 0 | id |
| `reuse_choices` | 0 | event_id |
| `reuse_events` | 0 | id |
| `reuse_outcomes` | 0 | event_id |
| `reuse_suggestions` | 0 | id |
| `schema_documents` | 64 | id |
| `share_decisions` | 0 | — |
| `share_members` | 7 | project_id, username |
| `shared_versions` | 0 | asset_id, version |
| `skill_agent_items` | 2 | evidence_id |
| `skill_boundaries` | 16 | task_id, epoch |
| `skill_deferrals` | 0 | task_id |
| `skill_evidence` | 10 | id |
| `skill_learning` | 2 | project_id |
| `skill_notes` | 1 | id |
| `skill_origins` | 7 | candidate_id |
| `skill_review_settings` | 2 | project_id |
| `skill_searches` | 12 | id |
| `skill_validation_runs` | 7 | candidate_id |
| `stage_consolidations` | 0 | id |
| `task_consolidations` | 11 | task_id |
| `task_event_context` | 17 | raw_id |
| `task_events` | 110 | task_id, run_id, seq |
| `task_proposals` | 4 | id |
| `task_skill_pins` | 4 | task_id, candidate_id |
| `team_activity` | 9 | id |
| `team_members` | 7 | username |
| `team_questions` | 0 | id |
| `users` | 7 | username |
| `wiki_bases` | 0 | page_id, revision |
| `wiki_commits` | 137 | token |
| `wiki_log` | 14 | id |
| `wiki_pages` | 8 | id |
| `wiki_skill_trials` | 11 | candidate_id |
| `work_files` | 0 | id |
| `workspace_activity` | 2 | task_id |
