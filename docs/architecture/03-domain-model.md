# 03 目标领域模型

[产品业务模型](01-business-model.md) · [现状架构盘点](02-current-system.md) · **目标领域模型** · [资源治理模型](04-governance.md) · [运行与演化模型](05-runtime-evolution.md) · [数据兼容与迁移方案](06-migration.md) · [UI 信息架构](07-ui-architecture.md)

> 2026-12-23 · 设计草案 v1 · 现状以 02 为准，目标规则待实现

## 实体关系与归属

目标模型沿用 [space_model](../../src/space_model.py) 的个人和共享两类空间。图中名字是逻辑实体，允许用既有表、只读视图或适配器承载。星号一侧允许零条记录。

```mermaid
erDiagram
    USER ||--o{ MEMBERSHIP : joins
    SPACE ||--o{ MEMBERSHIP : grants
    USER ||--o{ ENVIRONMENT : owns
    SPACE ||--o{ PROJECT : organizes
    PROJECT o|--o{ ENVIRONMENT : linked
    SPACE ||--o{ RESOURCE : owns
    RESOURCE ||--o{ RELEASE : publishes
    RELEASE ||--o{ DEPENDENCY : declares
    RESOURCE ||--o{ DEPENDENCY : required
    RESOURCE ||--o{ LISTING : distributes
    PROJECT ||--o{ REVIEW : archives
    PROJECT ||--o{ RECOMMENDATION : suggests
    RESOURCE ||--o{ RECOMMENDATION : targets
    ENVIRONMENT ||--o{ ENV_CHOICE : selects
    RESOURCE ||--o{ ENV_CHOICE : selected
```

图中只画项目推荐和环境选择。空间推荐、用户偏好、临时选择分别有自己的作用域。系统内置模板保持只读来源标识，派生成功后才创建空间自有资源。暂时找不到合法归属的旧记录由兼容入口读取，不伪造空间。

## 核心实体契约

| 实体与稳定键 | 必需信息 | 不变量与冲突处理 |
|---|---|---|
| Space / space_id | kind、owner、name、revision | personal 对 owner 唯一；shared 至少保留一名 Lead。转移所有权与更新成员在同一事务 |
| Resource / resource_id | space_id、kind、name、maintainer、revision | 仅一个所有空间。发布后不可原地改变类型。重名不能作为跨来源合并依据 |
| Project / project_id | space_id、name、manager、template、phase、status、revision | 本期仅共享空间承载正式团队项目。负责人须是该空间有效 member 或 lead。阶段值由模板校验 |
| Environment / environment_id | user_id、name、active、可空 project_id、revision | 每人至多一个网页默认环境。关联项目需具有有效成员资格。无仓库、无项目也能独立工作 |
| Release / resource_id + version_id | 内容定位、摘要、发布者、发布时间、依赖清单 | 已发布内容和依赖不可覆盖。界面版号不能替代内部 ID。动态知识库可无整库发布版 |
| Review / project_id + number | edit、author、正文、归档人和时间、快照 | 每个项目至多一份未归档稿。快照保留当时项目、成果标识、版号和名称，正文访问实时鉴权 |

资源的修订号 `revision` 用于拒绝并发覆盖。发布标识 `version_id` 用于复现内容。项目阶段变更只推进项目修订号，不产生资源版本。旧版 [space_review.change](../../src/space_review.py) 复用 author 写归档操作者，历史缺失的草稿作者不得推测。

## 关系如何保存

| 关系 | 推荐唯一键或承载方式 | 失效行为 |
|---|---|---|
| 归属 | Resource.space_id、Project.space_id、Environment.user_id | 转移必须单独审查，不能用改名或引用实现 |
| 引用 | space_id + resource_id，另存版本策略和操作者 | 上游不可用时显示失效，不复制正文 |
| 推荐 | 分开存空间推荐和项目推荐，后者按 project_id + phase + resource_id | 阶段变化后只展示匹配项；不删除个人选择 |
| 启用 | 用户或环境各自以主体 ID + resource_id 去重 | 环境可明确关闭继承项，删除覆盖后再继承 |
| 依赖 | 来源 release + 目标资源，含固定目标版本或动态读取策略 | 固定版本丢失时阻止相应依赖加载 |
| 绑定 | 环境默认助手、空间维护助手按各自作用域和用途唯一 | 维护绑定失效暂停任务；交互助手失效提示回退 |
| 派生 | 新 resource_id → 来源资源及版本或条目修订 | 新资源自有维护和审核记录，不继承原始授权 |
| 授权 | 资源、接收主体、操作集合、有效期和撤销记录 | 每次访问重验，授权撤回不能靠历史引用恢复 |

各关系保留专用约束。例如 [assistant_pins](../../src/assistants.py) 可继续承载发布依赖，[kb_grants](../../src/library.py) 继续表达知识库共享。统一解析接口只返回判定结果，无需把所有关系写到同一张表。

## 资源公共契约和类型差异

| 类型 | 专属内容与版本 | 运行约束 |
|---|---|---|
| Knowledge | kb_libraries 管库，kb_items 与 kb_history 管条目修订 | 按当前授权和检索范围读取，引用证据须记录条目及修订 |
| Skill | SKILL.md、允许的附件、测试及候选来源 | 读取说明不等于执行脚本 |
| Prompt | 模板、参数约束和发布版本 | 仅按需读取可用模板 |
| Agent | instructions、runtime、引用清单及发布时锁定的依赖 | 区分交互与 Wiki 维护，现阶段不开放 Agent 嵌套 |
| Tool | 协议、配置说明、连接要求 | 保留原 mcp 类型映射，连接凭据不进入目录和发布包 |

公共目录返回稳定 ID、类型、所属空间、显示名、维护者、可见摘要、当前可用版本和允许动作。目录项不可替代内容接口。类型能力由服务端按实现声明，例如支持发布、依赖、在线编辑、验证，未知能力默认不开放。字段验证沿用 [capabilities.validate](../../src/capabilities.py) 和 [team_skills.parse](../../src/team_skills.py)。

## 项目边界的关键变化

现有 [space_ipd](../../src/space_ipd.py) 按 team 寻址。改为独立 project_id 后，以下操作必须一起切换，避免项目甲改动项目乙。

1. **创建与关联。** 空间下创建普通或 IPD 项目。仓库经 [repository_identity](../../src/repository_identity.py) 规范化后仅提供候选。多项匹配由用户选择，服务端复核项目所属空间和环境所有者。
2. **阶段切换。** 在同一事务检查角色、启用状态、预期 revision 和目标阶段，写项目与历史。项目阶段助手和成果推荐按 project_id 读取。空间默认助手仍按 space_id 读取。
3. **归档。** 校验项目修订号、复盘编号、草稿修订号和成果版本。可选写库、写快照、变更状态、断开本项目环境、写历史共同提交。外部索引异步执行，失败重试，界面区分已入库与已索引。
4. **重启。** 必填原因，创建新的历史记录，下一次复盘单独编号。项目 ID 保持，旧档案、个人偏好和其他项目不变。
5. **成员离开。** 仅断开其失去资格的项目，重算依赖与访问。负责人离开时按当前规则移交空间所有者并写历史。无符合条件者暂停管理操作，交 Lead 处理。

## 模块之间的最小接口

| 建议接口 | 谁调用 | 返回结果 |
|---|---|---|
| `catalog.describe(actor, resource_id)` | 搜索、详情、项目推荐 | 授权后的摘要、来源与允许动作，不含运行指令 |
| `projects.attach(actor, environment_id, project_id, revision)` | Web、DSH 适配层 | 已确认关联及新修订，歧义拒绝写入 |
| `access.decide(actor, action, target, scope)` | 正文、发布、治理、运行服务 | allow、对外安全理由以及内部策略依据 |
| `runtime.resolve(actor, environment_id, session)` | Harness、MCP、配置预览 | 生效版本、来源、失效原因与可用依赖 |
| `events.record(run_id, event_id, facts)` | 运行、验证及反馈模块 | 幂等接收结果与可追溯关联 |

以上是内部契约建议，非已开放 HTTP 接口。模块只修改自身负责的数据，跨模块事务由业务用例协调。先用两个项目共用一座仓库、两个用户各有环境的夹具验证边界，再开放多项目写入。
