# 团队知识复用演示选题

仓库内置合成项目 C，可直接运行。其他基准样本仅供本地演示，按 [来源与校验清单](sources.csv) 从原始数据集取得相应文件，保留清单中的目录结构。

## 先选路线

|路线|学习任务|留出任务|可以回答的问题|
|---|---|---|---|
|Word 录用函|SkillLearnBench 1、3|2、4、5、6|修订技能后，能否同时处理保留与删除搬迁条款？|
|订单与库存|EvoAgentBench train 下 f841ddc、47ef842|test 下 1137e2b、c3525d4|换公司、换表格，能否迁移检查方法并重新判断业务规则？|
|汽车前灯采购|train 下 24d1e93|train 下 05389f7|采购报价比较如何适应供应商失效？两题仅作情景演示。|

目录名是任务原始 ID。一次只把当前题的独立文件夹复制到干净的执行工作区。不要把整个材料包、本文、测试代码或答案交给执行 Agent。所有文档仅供本地演示，邮件只生成草稿，不发送。将英文原题作为任务要求，附件按原名保留。技能库与 Wiki 从空项目开始，现有 SymPy 项目不参与。

## 主演示，约五分钟

1. 打开录用函第 1 题，展示模板、输入 JSON 和完成的 Word，核对条件段。原题约定的输出位置为 /root/offer_letter_filled.docx，Windows 演示时记录路径映射。用独立评测环境执行对应题目的官方测试。将输入、执行轨迹、产物和判定日志存入 Raw。
2. 让 Wiki Maintainer 从本次材料中归纳可复查的事实，打开来源。审核后让 Skill Proposer 提炼可复用步骤。仅对真实生成的内容做演示。
3. 换第 3 题，观察已有方法遇到另一种条件值时是否仍然正确。若发现遗漏，展示失败记录、同一 Wiki 页的修订差异、技能版本与回归结果。如果首次就通过，展示补充证据，不虚构失败或提升。
4. 用学习任务或另造的开发样例做技能验证，按平台流程审核。固定最终版本，切到全新会话运行第 2、4、5、6 题。第 6 题和第 1 题模板文件相同，不能作为新模板泛化证据。只有确实调用了独立测试并记录退出码才标为通过。
5. 补一段跨项目演示。项目 A 做服装订单月结和香水库存，检查汇总口径、异常明细与源表追溯。审核共享通用方法，在项目 B 按平台权限检索并派生。用配饰订单审计检查价格差异、整箱倍数以及单件例外，用节日展架任务检查清单版本、预算变动和 Word 邮件草稿。核对引用记录、目标项目的本地修改和源版本。若由人手工选择，标为人工复用。

## 对照记录

同题、同模型与预算、同工具、独立会话。分别跑空项目、仅 Wiki、Wiki 加已验证 Skill。学习结束后冻结，不允许一道留出题的反馈进入下一道。记录题号、条件、实际检索词与页面、技能版本、产物是否齐全、通过项、用时、模型 token、工具调用、人工修改。单列学习与审核成本。若平台自动注入技能，和 Agent 主动检索分开记录。业务题用原始要求逐项审核，另列客观核算结果，不与官方综合得分混用。

## 来源与复现范围

- [SkillLearnBench 录用函原题和每题 tests](https://github.com/cxcscmu/SkillLearnBench/tree/726e1f79b96b0cb3d729d0e55a1c847e0b5353ae/tasks/offer-letter-generator)。本地仅保留输入。1、3 与其他四题的分组是自定义的。
- [EvoAgentBench Knowledge Work 划分](https://huggingface.co/datasets/EverMind-AI/EvoAgentBench/blob/435524a37bd68b9603936caf098a0ad876862951/Knowledge%20Work/task_split.json)和 [GDPval 原始材料](https://huggingface.co/datasets/openai/gdpval)。项目 A/B 的组合是演示设计，保留原始 train/test 归属。
- sources.csv 记录输入来源与 SHA-256。未包含标准交付物、官方解答或评测环境。未跑模型或打分，不属于完整基准成绩。对外展示前检查材料中的姓名、联系方式和数据使用条件。

## 项目 C 离线对照

从仓库根目录执行 `python experiment-results/skill-transfer/run_comparison.py`。用 `--repeat 3 --output report.json` 可将三轮逐例结果写入新文件。每组启动独立 Python 进程并使用临时目录，默认不联网，不调用模型。

- [orders.json](project-c/orders.json) 是六笔独立合成订单。C 按供应商确认量起算，抵扣取消和交付数量。A、B 都按原订单起算，A 还忽略了取消量。
- [context.json](project-c/context.json) 冻结演示用的 A/r1、B/r2、S2/v2，按顺序给每组提供零至三项。这些是手写样例，未从生产市场导出。
- [计分脚本](../../experiment-results/skill-transfer/run_comparison.py) 保留标准答案，只向执行进程的标准输入提供任务、订单与当组上下文。数量与异常标记均正确才算该笔通过。漏报、误报单独按订单编号列出。临时目录提供工作区隔离，执行程序仍需可信。
- [默认执行程序](../../experiment-results/skill-transfer/offline_worker.py) 固定使用 C 的规则，记录与当地规则冲突的起算字段。各组持平是预期结果。只用于核对输入分组、计分和记录，无法衡量模型收益。
- 可用 `--worker 路径` 指定可信 Python 适配器。适配器每次开启独立会话，固定模型、工具和预算，读取标准输入 JSON，向标准输出写单个 JSON，含 quantities（订单号到数量）、alerts（异常订单号数组）、tokens、corrections 和实际采用来源。每次限时 120 秒。先核对总成本，确认后传 `--confirm-runs`，数值为重复次数乘四。
