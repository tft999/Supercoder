# 待完成 · Skill 质量评估与生命周期管理

状态为规划中。第五轮已能生成实验草稿，现有正式审核、历史技能配对验证和资源启用逻辑保持不变。本页列出的工作尚未接入正式流程。

参考 [SkillWiki 论文](https://arxiv.org/abs/2606.16523) 和 [上游代码快照 83e1f17](https://github.com/Huangdingcheng/SkillWiki/tree/83e1f175fefdd2cd184db009c07266fec8aa7639)。优先评估独立规则模块的适配成本。若引入源码，记录固定版本并保留上游 MIT 许可及版权声明。第三方组件另行核对。

## 质量评估

- [ ] 通过现有资源标识、来源、确切版本和内容摘要绑定评测对象。记录来源修订、测试集版本、模型、执行环境、验证器版本、运行标识和证据定位。历史记录缺少字段时标为未知。
- [ ] 为[实验草稿](09-skill-evolution-lab.md)增加人工复核的必测用例与独立留出集。先冻结清单，再运行评测。生成时推荐的用例不作为通过证据。
- [ ] 试接 SkillWiki 的 [verifier](https://github.com/Huangdingcheng/SkillWiki/blob/83e1f175fefdd2cd184db009c07266fec8aa7639/skillwiki/skillwiki/layers/skill_runtime/verifier.py) 确定性输出检查和 [evidence_gate](https://github.com/Huangdingcheng/SkillWiki/blob/83e1f175fefdd2cd184db009c07266fec8aa7639/skillwiki/skillwiki/layers/skill_governance/evidence_gate.py) 证据判定。分别展示接受、拒绝、待补证及理由。完整范围检查要显式传入必测清单，父版本关系需要单独适配。
- [ ] 复用 [配对验证](../../src/wiki_skill_loop.py) 与 [回归检查](../../src/skill_review.py)，对照无 Skill、原始材料、已发布版和候选版。并列展示证据可信度、独立任务数、新增通过、能力退化、重复运行差异、耗时及成本。
- [ ] 验收证据完整但效果持平、环境超时、证据错版、留出集泄漏、漏测及旧能力退化。证据通过不得自动推导出升级结论。

## 生命周期管理

- [ ] 对齐实验草稿、候选、验证、人工审核、发布、启用、停发、恢复和归档的现有状态，补足操作者、原因、父版本及转移记录。复用既有权限、版本和发布服务。
- [ ] 参考 SkillWiki 的 [evidence_applicability](https://github.com/Huangdingcheng/SkillWiki/blob/83e1f175fefdd2cd184db009c07266fec8aa7639/skillwiki/skillwiki/layers/skill_governance/evidence_applicability.py) 建立来源变更与依赖影响分析。按预算生成待复核和复测计划，区分适用、过期、未知和无效。
- [ ] 在桌面资源详情展示版本质量、证据链、上下游依赖、最近验证及恢复目标。来源撤权后隐藏派生证据，恢复前重新校验目标版本。
- [ ] 先在实验库旁路记录结果并对照现有审批。验证跨空间权限、固定版本、历史数据重放与撤权后再评估正式接入。初期不自动改变推荐、发布和启用。

## 调研验证

[可选接口试验](../../tests/optional/skillwiki_probe.py) 使用模拟数据。在独立安装上游依赖的环境中执行 `python tests/optional/skillwiki_probe.py <SkillWiki 仓库根目录>`。该脚本不接入产品，也不衡量模型效果。
