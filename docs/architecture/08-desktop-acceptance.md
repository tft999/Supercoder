# 桌面端验收与维护

本记录按产品迭代编号覆盖第五阶段第六至八轮、第六阶段代码治理和第七阶段离线验收。[迁移方案](06-migration.md) 的批次单独编号。这里没有执行生产停写、主写入方切换或旧表退役。

## 业务入口与责任

| 操作 | 页面与接口 | 维护边界 |
|---|---|---|
| 选择工作环境 | [Projects](../../web/Projects.tsx) 和 [SpaceDesktop](../../web/SpaceDesktop.tsx) | 查看其他环境不改变默认环境，项目与目录关联独立维护 |
| 选择版本、关闭、恢复继承 | [环境能力](../../web/EnvironmentResources.tsx) 和 [资源详情](../../web/ResourceProfile.tsx) | 共用 [选择请求](../../web/environmentChoice.ts) 与 [影响预览](../../src/environment_resources.py)，服务器检查环境所有者和当前授权 |
| 查授权和版本 | [资源策略](../../src/resource_policy.py) 和 [助手](../../src/assistants.py) | 授权决定允许集合，版本与环境选择进一步收窄范围。仅当前上架的外部版本可用 |
| 查看任务 | [任务记录](../../web/TaskRecord.tsx) 和 [任务读取](../../src/task_record.py) | 从同一读事务返回轨迹、运行批次、修订与技能使用，筛选保留原序号 |
| 查看证据 | [任务轨迹](../../src/task_trace.py) 和 [审核接口](../../src/knowledge_api.py) | 保留历史失败及原始证据权限。缺少最终必测项不能报告验收通过 |
| 复用技能 | [市场](../../src/skill_market.py) 和 [MCP](../../mcp_server/server.py) | 同一任务可测试旧版并产出新版。任务详情按冻结证据统计复用，不按搜索和启用次数统计 |

## 版本与异常处理

1. 读取 `GET /desk/environments/{id}/resources`。`override` 为 null 表示继承，为 0 表示关闭，正整数表示固定版本。没有环境的运行请求只读个人全局选择。`active_skills` 保留旧设置清单，工作台优先读取 `effective_skills`。
2. 新服务返回 `change_preview`。桌面端向同路径的 `/preview` 提交 `resource_id`、`revision`、`expected`、`mode` 和 `version`，服务端在回滚事务中计算影响。确认时将原请求和完整 `impact` 一起提交至基础路径。预览和确认之间不持有数据库锁。
3. 确认事务复核权限、资源修订、环境覆盖和助手变化。出现 409 后重新核对，禁止自动重试覆盖并发设置。旧客户端仍能不带 `impact` 保存，无法获得同样的影响比对，基础权限与版本校验仍执行。全局停用需核对已有固定项。
4. 有些旧服务仅返回 `pin_preview`，详情页沿用其静态依赖预览。完全缺少预览时详情页禁用快捷固定，环境页提示操作会直接生效。任务记录仅在 `record` 返回 404 时回退至 `trace` 和 `digest`。403 继续报告权限错误。
5. 目录和空间管理共用版本规则。受限条目在管理路径保留负责人所需的信息。反向查询助手依赖使用 `assistant_pins_by_resource` 索引，按助手版本正向加载依赖使用一次关联查询。未做生产并发压测。

## 可重复验收

在仓库根目录执行，后端 Python 安装项目依赖，浏览器 Python 另需 Playwright、Chrome 及项目依赖。安装前端依赖后先构建。可让两个 Python 指向同一环境。

```powershell
npm.cmd --prefix web run build
python tests/desktop_acceptance.py --browser-python python
python tests/desktop_acceptance.py --only desk_navigation resource_desktop task_desktop
```

脚本按后端、知识演化、桌面浏览器和 DSH 分组，每组内顺序运行。各用例使用临时目录或内存库。`output/verification/acceptance.json` 保存全量退出状态，`rerun.json` 保存单独复跑结果。脚本失败时先检查同名日志，解决后再全量复跑。`output/playwright/` 保存演示截图。不要对外发送原始日志或测试数据库。

### 历史库与本地模型

```powershell
python tests/history_rehearsal.py "D:\backups\pre-override\platform.db"
python tests/resource_semantic.py
```

将示例路径替换为静止的、尚未使用环境覆盖的 SQLite 一致性备份。脚本拒绝带 WAL 或回滚日志的路径，源文件以只读方式打开。对临时副本运行两次初始化，比对旧表原有列的数据多重集、用户环境可用版本和映射稳定性，执行完整性及外键检查。账号和令牌表不做逐行比较。脚本仅验证 SQLite，内容仓库和数据库的成对还原另按迁移方案执行。语义检索测试需要已缓存的 BGE 模型。

## 上线前仍需执行

- 保留一致时间点的 SQLite、Git 内容仓库与部署版本，验证恢复演练并记录切换后增量。已经出现多环境覆盖时，旧服务可能忽略关闭项，不能直接回退。
- 用实际部署版本核对浏览器、IDE、DSH、MCP 的环境绑定和撤权表现。离线脚本中的模型输出不代表真实模型质量，模拟数据不代表生产容量。
- 数据库切换、旧客户端下线、删除历史表要分别安排。保持旧链接和历史项目命名空间可用。

## 共享空间实验退役回归

[版本反馈测试](../../tests/skill_version_quality.py)覆盖旧路由下线、旧文件隔离、跨版本统计与成员权限。负责人和担任维护人的普通成员可见错误、缺口和建议次数，其他成员仅可见采用和有帮助次数。统计不返回反馈正文。[桌面浏览器测试](../../tests/space_desktop.py)覆盖旧书签回到概览和正式版本摘要。

## [团队 Skill 版本质量评估](11-skill-assessment.md)

运行 tests/skill_assessment_flow.py 核对权限、摘要、证据和历史版本隔离。tests/space_desktop.py 依次冻结两版相反规则，确认通过、待检查、未通过及行号展示。

## [第三阶段任务效果对照](12-skill-task-trials.md)

tests/skill_trials_flow.py 验证独立测试集、版本隔离、权限和证据判定。tests/space_desktop.py 运行 Word 文档三组对照，核对逐项结果。

## [第四阶段生命周期与发布建议](13-skill-governance.md)

skill_governance_flow 覆盖生命周期和治理建议。space_desktop 验证恢复影响与待审修订退化提示。

## [第五阶段共享空间质量中心](14-space-quality-center.md)

quality_center_flow 验证角色边界、版本任务和多级依赖。space_desktop 覆盖从退化筛选到提交复核、打开原资源的完整路径。

## 第六阶段 · 桌面跨页面验收

- [任务接口](../../tests/quality_center_flow.py)确认任务只出现在当前处理人的待办。提交后切换至负责人复核，处理人降权后提示重新指派，完结后从待办移除。摘要不得包含处理内容。
- [浏览器流程](../../tests/space_desktop.py)从退化筛选发起任务，经过待办核对确切版本、提交结果、审核中心复核、空间待审筛选，再从审核中心查看质量建议并人工发布。另模拟审核期间撤回送审，旧队列必须提示刷新。
- 使用临时账户和临时库。任务复核与能力审批分别验收。验证环境的人工批准不改动线上资源。
