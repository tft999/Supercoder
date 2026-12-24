# 06 数据兼容与迁移方案

[产品业务模型](01-business-model.md) · [现状架构盘点](02-current-system.md) · [目标领域模型](03-domain-model.md) · [资源治理模型](04-governance.md) · [运行与演化模型](05-runtime-evolution.md) · **数据兼容与迁移方案** · [UI 信息架构](07-ui-architecture.md)

> 2026-12-23 · 设计草案 v1 · 现状以 02 为准，目标规则待实现

## 迁移目标与停止条件

本文件是实施计划。本轮未运行迁移、未更改现有库或部署。优先保护个人数据边界、历史交付证据、资源固定版本和旧客户端兼容。迁移按独立模块逐批切换；同一批只能有一个写入权威。

**阻断切换的条件**包括授权范围变大、记录无故减少、同一来源映射到多个目标、固定版本漂移、无法恢复旧入口或出现无法解释的读结果差异。不能确认归属的记录继续使用旧权限路径，禁止默认导入企业公共空间。

## 预检与数据分层

1. 记录源实例标识、代码修订及未提交差异、表列索引与触发器、业务行数、引用缺口、内容仓库版本和客户端版本。先做 [02 的只读检查](02-current-system.md)，不通过启动应用探测库。
2. 区分三类输入。A 为本次实测旧库，缺 IPD、助手表与类型列。B 为已运行当前初始化的完整库，必须构造多轮复盘、助手固定依赖和跨空间引用。C 为缺部分列、重复映射或依赖已撤回的异常夹具。三类分别演练。
3. 暂停后台写任务，在一致性时间点备份 SQLite 和 [content_repo](../../src/content_repo.py) 管理的内容、关联附件及必要配置。活动 WAL 库使用 SQLite 备份接口，不单独复制主文件。备份受原访问控制保护，在隔离目录验证还原。向量索引单独核验可重建性。
4. 仅在副本先演练现有 [db.init_db](../../src/db.py) 初始化，分别记录初始化前后差异。A 中缺失的表按无此功能数据处理，不能为每个空间生成虚构项目。核实 [assistants.migrate](../../src/assistants.py) 对旧依赖的回填，当前可用版不能证明原始发布时使用了该版。

## 身份对照与回填

建议维护迁移批次、来源实例、来源类型、完整旧键、目标类型、目标 ID、源摘要、状态和复核依据。来源实例、来源类型、完整旧键共同唯一。复合键使用结构化序列化。重跑相同摘要跳过，变化项按修订号重验；跨来源多对一须有人工确认与保留的别名。

| 来源及键 | 目标 | 转换和安全边界 |
|---|---|---|
| kb_spaces.id、kb_teams.id | Space | 同 ID 关联，核实 owner、成员、个人唯一性。旧 team 名不当作组织 ID |
| kb_contexts.id、kb_project_details.context | Environment | 保留原 ID、用户、默认标记、仓库和工具设置；kb_context_books 按原选库映射 |
| space_ipd.team | Project | 每条已有记录产生稳定独立 ID，保留 enabled、状态、负责人和仓库；无记录不自动创建 |
| space_ipd_history、space_reviews | 项目历史和复盘 | 旧 team 通过映射找项目，原 revision、number、快照、文档链接不变，新增字段未知则标未知 |
| space_phase_picks、space_context_link | 项目推荐与环境关联 | 换为 project_id，复核环境所有者资格。无效关联进入异常清单，已归档项目不得恢复关联 |
| space_assistants、space_wiki_profile、kb_recommendations | 空间或项目设置 | 空 phase 保持空间默认，阶段助手映射到原 IPD 项目；Wiki 策略和空间仓库推荐保留空间范围 |
| projects.id | 旧项目别名或独立正式项目 | 核对 owner、share_members、项目类型、内容来源和负责人确认。无可靠空间依据时留在旧路径 |
| project_tasks、project_knowledge_spaces、project_lineage、project_templates | 历史项目相关数据 | 原任务、模板、知识根路径和血缘 ID 不重写。通过别名读取，迁移不得搬动内容目录 |
| kb_libraries、kb_items、kb_history | Knowledge 及条目修订 | 保留库 ID、条目级历史、来源与权限。市场 listing ID 只能映射到目录项 |
| desk_skills、desk_skill_versions | 团队资源及发布版 | 类型列缺失先按旧解析器验证；mcp 映射 Tool。保留 current、listed、修订、附件和内容摘要 |
| market_skills、market_versions | 历史资源及发布版 | 来源键与 desk 分开。保留 version.id、number、candidate_id 和 wiki_revision，不按标题合并 |
| market_bindings、task_skill_pins、skill_evidence | 历史使用证据 | 保持项目、任务、候选和原始证据链，不转换成用户启用 |
| desk_skill_choices、desk_assistant_defaults | 用户启用、环境覆盖、环境默认 | project 为空才是用户级。非空只映射到同用户的环境。默认助手需有效启用 |
| assistant_pins、space_cap_refs | 依赖与引用 | 按原版本映射并核验内容。仅能推测版本时标记待复核，禁止静默选新版 |

### 历史项目的三种结果

- 已确认与一个 IPD 项目同源，且成员权限逐项对齐时，可指向同一目标，保留两套来源键。权限差异不能直接取并集。
- 只有所属空间已确认时，创建独立项目并沿用受限成员边界。若目标尚不支持该隔离，继续旧入口。
- 没有明确归属，或多个候选仅有名称、仓库、负责人相同，进入人工复核。样本的 4 个旧项目均不能仅凭统计结果自动合并。

## 分批上线与回退

| 批次 | 改造与切换条件 | 回退方法 |
|---|---|---|
| 0 基线 | 副本可还原，A/B/C 结构报告完成，幂等回填两次无重复 | 丢弃演练副本，源库不变 |
| 1 身份解析 | 增量增加映射，旧写入保持权威。新路径仅并行比对可见集合、项目和环境 | 关闭新读取，保留对照记录 |
| 2 资源目录 | 按来源逐类接入，比较版本摘要、权限、历史链接和列表数量 | 按类型切回原查询，继续旧写入 |
| 3 授权与运行 | 新旧解析用同一输入比较。DSH、MCP、Web 的允许集合与固定版本一致，拒绝路径无越权 | 关闭新解析，失效缓存，重验旧接口 |
| 4 写入切换 | 短暂停写、追平增量、完成对账，切换单一写入方。先禁止旧结构不可表达的第二项目和多环境版本 | 仍可表达时从变更日志回放、对账后切回旧写入 |
| 5 新能力 | 新客户端明确传 project_id，歧义场景拒绝旧写。验证隔离后开放多项目和多环境覆盖 | 关闭新功能入口，保留新数据与兼容读取，修复后继续。禁止强行压回单项目结构 |
| 6 退役 | 确认旧调用、依赖任务、链接和审计留存需求已处理，独立评审清理范围 | 本轮不删表。破坏性清理另行安排 |

切换后若出现数据损坏，先暂停写入、保存故障现场和切换后增量，在隔离副本恢复一致性备份并重放已确认变更。完成权限和版本对账后再恢复服务。无法无损重放时保持只读并列出受影响记录，不能直接覆盖新写入。

## 兼容规则

- 旧 `/desk/spaces/{team}/ipd` 和 `/review` 依赖单一项目。在兼容映射明确时只访问原项目；出现歧义时返回 409 和选择提示，禁止按最近更新自动选项目。
- 旧 `#projects/{id}`、助手请求 `project`、Harness 的 `project_id` 在原环境接口保持环境含义。新契约分别命名 environment_id 与 project_id，按端点转换，不能全局替换字段。
- 旧 `/projects/{project_id}`、`/skills/{sid}/space` 保留历史命名空间与原授权校验。新资源链接只在映射确认后跳转。遇到旧客户端无法呈现的配置须禁止有损写回。

## 只读对账与验收

下列查询在本次样本的结果依次为 0、0、0、1、0。第四项是环境限定选择数量，迁移后必须仍有一条等价限定记录，其他环境不得继承。目标库按来源映射逐条比对，不能只看总数。

```sql
SELECT count(*) FROM project_tasks t LEFT JOIN projects p ON p.id=t.project_id
WHERE p.id IS NULL;
SELECT count(*) FROM market_bindings b LEFT JOIN market_versions v ON v.id=b.version_id
WHERE v.id IS NULL;
SELECT count(*) FROM desk_skill_choices x LEFT JOIN desk_skill_versions v
ON x.skill=v.skill AND x.version=v.version WHERE v.skill IS NULL;
SELECT count(*) FROM desk_skill_choices WHERE project<>'';
SELECT count(*) FROM desk_skill_choices x LEFT JOIN kb_contexts e
ON x.project=e.id AND x.username=e.username WHERE x.project<>'' AND e.id IS NULL;
```

| 验收范围 | 现有入口 | 需要增加的断言 |
|---|---|---|
| 项目与复盘 | [IPD](../../tests/space_ipd_flow.py)、[复盘](../../tests/space_review_flow.py) | 同空间两个项目同阶段，甲归档只断开甲，乙快照和推荐不变 |
| 资源与授权 | [发现](../../tests/resource_discovery_flow.py)、[能力](../../tests/capabilities_flow.py) | 同名异源不合并，已下架和私人正文不扩散 |
| 助手与工作环境 | [助手](../../tests/assistants_flow.py)、[环境](../../tests/desk_projects.py) | 固定依赖与升级前摘要一致，显式关闭不被继承覆盖 |
| 客户端 | [Harness](../../tests/harness_knowledge.py)、[DSH 知识](../../dsh/check_knowledge.mjs)、[DSH 工作区](../../dsh/check_workspace.mjs) | 老客户端遇多候选拒绝误写，网页和本地选择一致 |
| 历史演化 | [修订](../../tests/skill_revision.py)、[条件](../../tests/skill_conditions.py) | 由交付回查任务、候选、发布版、验证结果，证据无丢失和重复 |

以上为未来验收计划，未在本轮执行迁移或业务回归。

## 共享空间实验退役

本次保留全部正式资源标识、历史发布版本、反馈与环境绑定。旧实验库独立留存，不参与主库初始化或回填。升级时同步更新服务和静态资源，按[兼容说明](09-skill-evolution-lab.md)处理旧文件。

## [团队 Skill 版本质量评估](11-skill-assessment.md)

新增 skill_contracts 和 skill_assessments 两张表，仅在冻结和运行时写入。旧版 Skill 无需回填。按主库统一备份，升级后核对资源标识、历史发布版本及环境选择。

## [第三阶段任务效果对照](12-skill-task-trials.md)

新增 skill_trials 表，不修改旧发布、反馈及静态内容检查记录，不导入项目任务结果。历史版本按需运行，计划变化时旧证据标为不适用。

## [第四阶段生命周期与发布建议](13-skill-governance.md)

复用已存修订、事件与评测计划，无新增业务表。原先未记录模板摘要的派生版本需要复测，其他旧计划格式保持可用。

## [第五阶段共享空间质量中心](14-space-quality-center.md)

主库新增 skill_quality_tasks 表及未结任务唯一索引，离开空间或降为只读时解除未结任务指派。旧资源不回填治理任务。
