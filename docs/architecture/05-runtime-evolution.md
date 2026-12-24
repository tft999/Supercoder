# 05 运行与演化模型

[产品业务模型](01-business-model.md) · [现状架构盘点](02-current-system.md) · [目标领域模型](03-domain-model.md) · [资源治理模型](04-governance.md) · **运行与演化模型** · [数据兼容与迁移方案](06-migration.md) · [UI 信息架构](07-ui-architecture.md)

> 2026-12-23 · 设计草案 v1 · 现状以 02 为准，目标规则待实现

## 从用户选择到本轮生效

[team_skills.act](../../src/team_skills.py) 现以 `(username, skill)` 唯一记录启用版本。`project=''` 表示通用，非空值是个人环境 ID。该结构不能同时保存同一用户在环境甲用 v1、乙用 v2 的独立选择。[assistants.default / runtime](../../src/assistants.py) 已支持环境默认助手和本轮覆盖。目标在保留这些语义的基础上增加多环境差异。

```mermaid
sequenceDiagram
    participant D as DSH 会话
    participant H as Harness 适配器
    participant S as 后端解析服务
    participant A as 授权与版本检查
    D->>H: 当前目录、环境和临时选择
    H->>S: 请求本轮配置
    S->>A: 复核用户、项目、启用项及固定依赖
    A-->>S: 允许范围和失效原因
    S-->>H: 助手、可用清单、推荐与警告
    H-->>D: 本轮可用能力
    D->>H: 按需请求指定 Skill 或 Prompt
    H->>S: 目标 ID 与当前选择
    S->>A: 再次检查访问与实际版本
    S-->>D: 内容或拒绝原因
```

入口见 [knowledge.mjs](../../dsh/team-project/knowledge.mjs) 与 [harness_knowledge.run](../../mcp_server/harness_knowledge.py)。适配层组合 `/desk/assistants/runtime` 和 `/desk/skills/runtime`。普通 Skill 与助手依赖走不同读取路径，迁移后必须给出相同的版本与权限判定。

## 配置解析契约

1. **确定身份与上下文。** 先确认账号、环境所有权和关联有效性。仓库只能给出候选。会话选择按账号、服务端、环境和会话隔离，任一变化即丢弃旧临时选择。
2. **收集配置。** 从系统默认、个人、环境、会话依次覆盖。每项为 inherit、off 或指定 ID 与版本。未指定表示继承，显式关闭阻止下层默认重新出现。项目推荐单独返回。
3. **按类型合并。** 助手为单选。Skill 与 Prompt 按资源 ID 合并，排除项优先。知识范围使用显式选库与有效权限的交集；空范围不自动扩大到全局。会话临时选库必须重新鉴权。企业禁用属于硬约束。
4. **检查完整性。** 校验所选版本、依赖和用途。缺少固定版本不能替换为最新版。按需读取时重验，避免准备和执行之间发生撤权。缺失必需依赖时停止使用该配置。
5. **返回可解释结果。** 目标输出包括 environment_id、可空 project_id、active_agent、effective_resources、recommendations、warnings 和每项来源。配置预览与实际运行调用同一判定逻辑。权限不足时只返回安全提示。

| 场景 | 结果 | 不允许的副作用 |
|---|---|---|
| 用户启用 A v1，环境甲设为 off，乙继承 | 甲不加载，乙使用 v1 | 不改用户默认 |
| 环境甲固定 A v2，乙继承用户 v1 | 两环境独立生效 | 不覆盖另一环境的版本 |
| 环境默认助手 X，会话临时使用 Y | 本轮 Y，取消覆盖后 X | 临时切换不写默认 |
| 会话明确关闭助手 | 通用角色 | 不恢复环境助手，直到用户选择继承 |
| 项目推荐 Z，用户未采用 | 显示推荐来源 | 不写启用或默认记录 |
| 指定助手被撤回 | 交互模式提示后用通用角色，组件读取拒绝 | 不暗中改用另一助手 |
| Wiki 维护助手失效 | 暂停对应自动运行并通知维护者 | 不以更高权限的通用助手继续写库 |

后两行区分交互和后台任务的目标行为。当前 Agent 依赖中，`ready` 可按需读取，`scope` 表示知识未进入范围，`manual` 表示 MCP 需手工配置，`oversize` 表示超过加载限制，`unavailable` 表示不可用。是否阻断由用途与必需性决定，不能将所有非 ready 项都当作已执行。

## 一次运行的可追溯数据

以下为逻辑记录。可通过旧表适配，实施前不要求新增四张物理表。

| 记录 | 最小字段 | 约束 |
|---|---|---|
| Run | run_id、actor、触发类型、environment_id 或 binding_id、project_id、开始与结束时间、状态 | 后台任务允许无个人环境。记录当时关联，项目切换后不回写历史 |
| UsageEvent | event_id、run_id、来源、来源事件键、类型、资源与版本、task_id、发生与接收时间、结果 | 来源与事件键唯一；重传只计一次。无运行的浏览事件允许 run_id 为空 |
| Evidence | evidence_id、事件或交付引用、候选、版本摘要、验证方式、结果、验证者 | 可回查原记录；过期或不匹配标为不可验证 |
| Feedback | feedback_id、资源版本、可选 run_id、评价类别、处理状态、责任人 | 主观评价与验证结果分开，不伪造任务关联 |

只采集已获授权的最小元数据。默认不记录原始提示词、完整对话、私有路径、文档正文、工具参数或连接凭据。原始证据留在原权限域，跨空间只提供获准的汇总。实施前由组织指定保留期和删除规则；未配置时不开启新增明细采集。审计与产品统计分别授权。

## 哪些记录能支持演化

| 证据级别 | 可用来源 | 可支持的判断 |
|---|---|---|
| 发现、启用、加载 | skill_searches、desk_skill_events、运行时读取记录 | 接触过或配置过；不能证明实际使用 |
| 使用、交付 | reuse_events、task_events、project_tasks、task_skill_pins | 仅在任务、候选、版本摘要和实际使用记录可关联时计入对应任务 |
| 成果采纳、反馈 | reuse_outcomes、desk_feedback、feedback_steps、memory_feedback | 用户或接收方评价，不能单独证明自动验证通过 |
| 测试与独立验证 | skill_evidence、skill_validation_runs、wiki_skill_trials | 分开标注真实交付证据与发布前验证，后者不冒充真实使用 |

历史任务须保留 [skill_cycle](../../src/skill_cycle.py) 的选择和固定逻辑、[wiki_skill_loop](../../src/wiki_skill_loop.py) 的验证条件及 [quality](../../src/quality.py) 的反馈流转。desk_usage 是按日期和模型汇总的调用量，不能拆回具体资源事件。

### 演化流程和衡量方式

维护者查看证据 → 提出改进 → 生成可审查候选 → 对照原版验证 → 人工审核 → 发布新版本。失败候选保留原因，原发布版继续可用。知识整理参照 [library_wiki](../../src/library_wiki.py) 的预览和维护权限，不能将条目修订直接套用能力发布流程。

例如 v2 有 30 次加载，关联 10 个去重任务，其中 8 个已交付，6 个明确采纳，1 个拒绝，1 个未评价。报告应同时给出已评价采纳率 6/7、评价覆盖率 7/8 和未交付数 2。多个资源参与同一任务时标明共同参与，不能把整体效果归功于单一资源。比较版本时还需按任务类型、难度、窗口和验证方法分组。

## 运行验收

以 [harness_knowledge](../../tests/harness_knowledge.py)、[assistants_flow](../../tests/assistants_flow.py)、[skill_conditions](../../tests/skill_conditions.py) 为回归入口。补测同一账号跨环境覆盖、换号后临时状态清除、解析后撤权、重复事件、乱序反馈、无环境的维护任务和历史版本缺失。对比 Web 预览、DSH 实际选择与 MCP 返回的资源 ID、版本、范围及拒绝原因。模拟运行不足以证明真实模型采纳，需单列人工验收。

## 正式学习与反馈边界

项目任务归纳、Wiki 修订和 Skill 提案沿用现有验证与审核流程。团队版本反馈按确切版本计数，不推断任务成功率，不触发自动修订、发布或升级。停用共享空间实验不改变任务证据的可见范围。

## [第三阶段任务效果对照](12-skill-task-trials.md)

团队 Skill 复用项目验证器调用协议，测试集按资源单独配置。对照无 Skill、上一发布版和本版，待审修订则以当前发布版为基线。缺证不计分，任何通过转失败均标记退化。
