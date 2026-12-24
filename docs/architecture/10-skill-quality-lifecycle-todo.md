# 待完成 · Skill 质量评估与生命周期管理

第二阶段已接入[团队 Skill 版本质量评估](11-skill-assessment.md)，第三阶段已接入[任务效果对照](12-skill-task-trials.md)。第四阶段接入[生命周期与发布建议](13-skill-governance.md)。人工审批权和资源启用逻辑保持不变。未勾选项目仍在规划中。

参考 [SkillWiki 论文](https://arxiv.org/abs/2606.16523) 和 [上游代码快照 83e1f17](https://github.com/Huangdingcheng/SkillWiki/tree/83e1f175fefdd2cd184db009c07266fec8aa7639)。优先评估独立规则模块的适配成本。若引入源码，记录固定版本并保留上游 MIT 许可及版权声明。第三方组件另行核对。

## 质量评估

- [x] 绑定团队资源标识、确切发布版本和包摘要。支持冻结文本检查契约、服务端运行、证据定位、版本健康提示及恢复来源。
- [x] 按资源配置任务验证器，确认后固定版本快照、测试集配置摘要和运行计划。支持发布版与已有基线的待审修订、固定用例和可选留出集。
- [x] 对照无 Skill、基线与候选。检查逐项退化、效果持平、超时、证据缺项和计划变化。
- [ ] 补充外部验证器代码及实际模型版本核验、独立数据集内容查重和泄漏检测。
- [ ] 为首次发布前的团队草稿增加人工复核的必测用例与独立留出集。先冻结清单，再运行评测。生成时推荐的用例不作为通过证据。
- [ ] 试接 SkillWiki 的 [verifier](https://github.com/Huangdingcheng/SkillWiki/blob/83e1f175fefdd2cd184db009c07266fec8aa7639/skillwiki/skillwiki/layers/skill_runtime/verifier.py) 确定性输出检查和 [evidence_gate](https://github.com/Huangdingcheng/SkillWiki/blob/83e1f175fefdd2cd184db009c07266fec8aa7639/skillwiki/skillwiki/layers/skill_governance/evidence_gate.py) 证据判定。分别展示接受、拒绝、待补证及理由。完整范围检查要显式传入必测清单，父版本关系需要单独适配。
- [ ] 复用 [配对验证](../../src/wiki_skill_loop.py) 与 [回归检查](../../src/skill_review.py)，对照无 Skill、原始材料、已发布版和候选版。并列展示证据可信度、独立任务数、新增通过、能力退化、重复运行差异、耗时及成本。
- [ ] 验收跨任务近似样本泄漏、重复运行波动及历史最佳版本能力退化。证据通过不得自动推导出升级结论。

## 生命周期管理

- [x] [改进提案与发布复核](15-skill-improvements.md)关联版本反馈、治理任务、固定回归用例与修订，核验通过后由负责人审批，复核失败可再次修订。

- [x] 在[共享空间资源质量中心](14-space-quality-center.md)汇总团队 Skill 的风险与版本趋势，跟踪同空间助手和项目推荐路径，支持版本任务指派、提交和复核。

- [x] 统一修订转换规则，分开展示团队发布、市场分发与待审状态。提供发布前质量报告、证据通过、建议退回和待补证提示。
- [x] 展示直接模板来源、恢复关系、版本检查证据及当前空间助手依赖。模板或计划变化后提示复测，恢复前展示影响。

- [ ] 对齐团队草稿、候选、验证、人工审核、发布、启用、停发、恢复和归档的现有状态，补足操作者、原因、父版本及转移记录。复用既有权限、版本和发布服务。
- [ ] 参考 SkillWiki 的 [evidence_applicability](https://github.com/Huangdingcheng/SkillWiki/blob/83e1f175fefdd2cd184db009c07266fec8aa7639/skillwiki/skillwiki/layers/skill_governance/evidence_applicability.py) 建立来源变更与依赖影响分析。按预算生成待复核和复测计划，区分适用、过期、未知和无效。
- [ ] 扩展到跨资源的多级依赖图和历史授权变化，核对跨空间派生关系的可见性。
- [ ] 先用离线样本对照评测结果和现有审批结论。验证跨空间权限、固定版本、历史数据重放与撤权后再评估正式接入。初期不自动改变推荐、发布和启用。

## 调研验证

[可选接口试验](../../tests/optional/skillwiki_probe.py) 使用模拟数据。在独立安装上游依赖的环境中执行 `python tests/optional/skillwiki_probe.py <SkillWiki 仓库根目录>`。该脚本不接入产品，也不衡量模型效果。
