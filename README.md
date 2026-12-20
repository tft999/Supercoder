# Supercoder

在 DeepSeek Harness 的 **Team Project** 中执行任务，在浏览器中查看证据、审核 Wiki 修订、验证技能和复用团队经验。

工作结果先交付。获得授权后，Wiki Maintainer 在后台整理证据，审核人检查差异。Wiki 通过且有独立用例时，Skill Proposer 可以提出技能，验证结果决定是否发布。常规任务不会自动批准修订或上传源码。

## 本机启动

推荐 Windows、Python 3.11、Git 和 Node.js 22.12+。在项目根目录打开 PowerShell。首次安装执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
```

启动团队工作台。

```powershell
.\.venv\Scripts\python.exe run.py
```

初次启动时在终端为 `admin` 设置至少 10 位的密码。在 [本机工作台](http://127.0.0.1:8030/) 登录，新建项目和任务。工作台与 API 共用一个端口。修改前端代码后重新构建。

用另一个终端执行 `.\.venv\Scripts\python.exe run.py --add-user 用户名` 创建其他账号，然后在「项目设置」中授权成员或审核人。跨项目经验需经另一位有权限的用户批准，接收项目可以在「跨项目复用」中检索、引用。

## 连接 DeepSeek Harness

```powershell
.\dsh\install_dsh_plugin.ps1 -Python "$PWD\.venv\Scripts\python.exe"
```

1. 脚本会在 DSH 主目录安装 Team Project 技能，备份同名不同内容的文件，并在本项目生成插件。测试时可指定 `-DshHome "$PWD\.tmp\dsh"` 隔离安装。
2. 在 DeepSeek Harness 的插件管理中添加本地目录 `dsh/bundle-built/team-project`。已有同名插件时只启用一份。移动仓库或 Python 环境后重新生成插件。
3. 新建会话，选择 **Team Project**。按提示在本机窗口登录，或从网页「项目设置」生成一次性配对码。不要在聊天里发送密码或令牌。
4. 选定项目后，直接描述任务，例如“完成当前工作区的导出任务，运行已有测试并告诉我结果”。采集范围、后台委派和审核按授权分别进行。工作台的首页显示待审事项，任务详情保留时间线和证据。

## 可选的 HTTP 实训

```powershell
.\.venv\Scripts\python.exe run.py --workshop
```

在 [实训工作台](http://127.0.0.1:8031/) 使用 `demo` 和本机 `.runtime/workshop/demo.password` 内的随机密码登录。在 Team Project 里说“执行本轮 HTTP 实训”，也可以在网页点「执行本轮」。等待后台生成提案后，核对请求证据、Wiki 差异、策略和验证范围，再选择通过或退回。

前三轮分别处理监控探针、新闻正文和归档续传。每次批准都会对照六项验证，第四轮使用三个留出样例盲验。实训在本机发起 HTTP 请求，使用确定性规则生成修订建议，无需外部模型。该流程与常规项目的原生子智能体分开。

## 数据与配置

- `src/` 包含 FastAPI、SQLite、Git 内容管理、检索、审核和技能验证。Markdown 模板在 `knowledge_assets/upstream/`。浏览器工作台在 `web/`，使用 React、TypeScript、Tailwind CSS 和 React Flow。
- `mcp_server/` 提供 Team Project 工具。`dsh/` 包含插件守卫、子智能体配置、技能和本机实训。
- `.runtime/team/` 和 `.runtime/workshop/` 各自保存 SQLite、凭据和版本化的内容。备份时保留内部 Git 目录。请限制本机目录的访问权限，不要提交运行数据。
- 默认只监听回环地址，每种模式运行一个进程。当前定位是本地工作台，未经公网部署安全审计。
- 默认离线运行，技能检索使用 BM25。启用语义检索前，先确认数据可发送给所选服务，再设置环境变量 `SKILL_EMBEDDING_PROVIDER=siliconflow` 和 `SILICONFLOW_API_KEY`。模型密钥只放在服务端。
- 常规项目验证需要配置可信的 `WIKISKILL_EVALUATOR=模块名:函数名`。函数接收技能正文和单个用例，返回含布尔值 `passed` 和可选 `detail` 的字典。验证器会在服务进程执行，仅加载自己信任的代码。HTTP 实训自带专用验证器。

## 离线回归

```powershell
.\.venv\Scripts\python.exe tests/team.py
.\.venv\Scripts\python.exe tests/workshop.py
.\.venv\Scripts\python.exe tests/restart_chain.py
node dsh/check_guard.mjs
node tests/background.mjs
```

覆盖登录与项目隔离、MCP 项目选择、四轮实训、过期审核、验证中断恢复、技能复用和后台委派生命周期。测试使用临时数据，后台委派测试使用模拟的 Harness 服务。
