import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { createHash, randomUUID } from "node:crypto";

const sha = (x) => createHash("sha256").update(x).digest("hex");
const bridge = "mcp__teamproject__workspace_flow";
const text = { type: "string" },
  flag = { type: "boolean" };
const strings = { type: "array", items: text };
const inputs = {
  action: {
    type: "string",
    enum: [
      "open",
      "bind",
      "create",
      "unbind",
      "begin",
      "resume",
      "pause",
      "deliver",
      "use",
      "decline",
      "remember_again",
      "learning",
    ],
  },
  title: text,
  name: text,
  project_id: text,
  task_id: text,
  summary: text,
  confirmed: flag,
  independent: flag,
  versions: strings,
  refs: strings,
  replace: strings,
  outcome: { type: "string", enum: ["success", "partial", "failure"] },
  mode: { type: "string", enum: ["wiki", "validate", "off"] },
  used_references: {
    type: "array",
    items: {
      type: "object",
      properties: {
        version_id: text,
        kind: { type: "string", enum: ["raw", "project_wiki"] },
      },
      required: ["version_id", "kind"],
      additionalProperties: false,
    },
  },
};

function checkpoint(s, state) {
  if (!s.learning?.file) return;
  const { file, counts } = s.learning;
  const tmp = file + "." + randomUUID();
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    fs.writeFileSync(
      tmp,
      JSON.stringify({ state, counts, updated: Date.now() }),
      { mode: 0o600 },
    );
    fs.renameSync(tmp, file);
  } catch {
    s.learning.unsaved = true;
  }
}

export function recordProgress(s) {
  checkpoint(s, "working");
}

function reset(s) {
  s.step = 0;
  s.suspend = null;
  s.project = s.task = s.selectedTask = "";
  s.learning = s.version = s.receipt = s.need = null;
  s.auto = new Set();
  s.wiki = new Set();
}

function lastMessage(session) {
  const nodes = session.surface?.nodes || [];
  for (let i = nodes.length - 1; i >= 0; i--) {
    const e = session.eventAt(nodes[i]);
    if (e?.type !== "user/message" || e.data.source?.kind !== "user") continue;
    const text = e.data.content
      .filter((b) => b.type === "text")
      .map((b) => b.text)
      .join(" ")
      .slice(-600);
    return text.split("用户需求：").at(-1);
  }
  return "";
}

export function registerWorkspace(ctx, state, localTool, snapshot) {
  const sessions = new WeakMap();
  function suspend(session) {
    const s = sessions.get(session);
    if (!s) return;
    checkpoint(s, "paused");
    const pause = s.suspend;
    s.suspend = null;
    if (pause) void pause().catch(() => {});
  }
  ctx.on("session/event", (session, event) => {
    if (event.type !== "turn/end") return;
    suspend(session);
  });
  ctx.on("session/disposed", (session) => {
    suspend(session);
    sessions.delete(session);
  });
  const description =
    "团队工作入口。open 自动核对身份、项目、可继续任务和已授权经验。首次 bind(project_id) 或 create(name) 须用户明确同意，传 confirmed=true。begin(title) 登记工作并查技能；resume(task_id) 续办，pause 暂停，deliver(summary,outcome,used_references) 交付并归档实际引用来源。新版本先询问，use(versions,refs) 或 decline(versions) 记住本次版本选择。仅本次不用传 begin(independent=true)。learning(mode) 开关后台学习，unbind 解除目录关联，remember_again 清除忽略记录。授权操作须 confirmed=true。";
  ctx.tools.register(
    localTool(
      "team_work",
      description,
      inputs,
      ["action"],
      async (args, exec) => {
        const s = state(exec.agent);
        const capture = s.capture;
        if (capture && !["pause","deliver"].includes(args.action))
          throw Error("当前工作正在记录检查，请先交付或暂停。");
        const session = exec.agent.session;
        const root = session?.header?.cwd;
        if (!root || !session.id || !path.isAbsolute(root))
          throw Error("无法识别会话起始目录，请使用原有项目流程。");
        const real = fs.realpathSync(root);
        const workspace = sha(
          process.platform === "win32" ? real.toLowerCase() : real,
        );
        const tool = ctx.tools.get(bridge);
        if (!tool) throw Error("请更新 Team Project 插件或使用原有项目流程。");
        const data = { ...args };
        const message = lastMessage(session);
        if (
          data.action === "deliver" &&
          /等我(?:下(?:一|个)步|确认|回复|通知)|先暂停|先不要(?:交付|结束|提交)|暂不(?:交付|结束)|待会(?:儿)?继续|稍后继续|pause (?:here|for now)|wait for my (?:approval|confirmation|next)/i.test(
            message,
          )
        )
          data.action = "pause";
        if (
          data.action === "begin" &&
          s.project &&
          !s.enrolled &&
          /(?:授权|启用|开启).{0,90}后台学习/.test(message) &&
          s.role === "owner" &&
          !args.independent
        )
          return {
            state: "check_learning",
            message:
              "用户提到了后台学习。若已明确授权，请在登记新工作前先调用 learning。未授权或暂不启用时以 independent=true 继续本次工作。",
          };
        if (
          !data.project_id &&
          s.project &&
          !["create", "open", "bind"].includes(args.action)
        )
          data.project_id = s.project;
        if (["pause", "deliver"].includes(args.action)) {
          if (
            !s.task ||
            (args.task_id && args.task_id !== s.task) ||
            data.project_id !== s.project
          )
            throw Error("请先恢复对应的工作任务。");
          if (capture) {
            if (capture.task !== s.task || capture.pending.size || capture.error)
              throw Error("仍有未完成的检查，请核对本地回执。");
            if (data.action === "deliver" && (data.outcome || "success") === "success") {
              const latest = capture.latest;
              if (capture.checks < 2 || latest?.exit !== 0 || snapshot(capture.root, capture.files) !== latest.hash)
                throw Error("交付前请在工作目录前台复测，确保基线和最终通过结果齐全，且文件未再修改。");
              fs.writeFileSync(capture.log+".ready", JSON.stringify({count:capture.count,hash:latest.hash}),{mode:0o600});
            }
          }
          data.task_id = s.task;
          if (s.learning) data.counts = s.learning.counts;
        }
        if (s.account && args.action !== "open")
          data.expected_account = s.account;
        if (!data.title && ["use", "decline"].includes(args.action))
          data.title = s.lastGoal;
        if (data.title) s.lastGoal = data.title;
        checkpoint(s, "paused");
        const old = s.learning;
        if (s.suspend && !["pause", "deliver"].includes(data.action))
          await s.suspend().catch(() => {});
        const value = await tool.execute(
          { workspace, session: sha(session.id), data: JSON.stringify(data) },
          exec,
        );
        const raw = value.content.find((c) => c.type === "text")?.text;
        let result;
        try {
          result = JSON.parse(raw);
        } catch {
          return { state: "error", message: raw || "未连接平台" };
        }
        if (result.state === "error") return result;
        if (capture && !["delivered","paused"].includes(result.state))
          throw Error("未收到交付或暂停确认，保留当前检查。");
        reset(s);
        s.capture = null;
        if (
          result.state === "delivered" &&
          old?.file &&
          old.task === result.task_id
        ) {
          try {
            fs.unlinkSync(old.file);
          } catch {}
        }
        if (result.account) s.account = result.account;
        if (result.state === "paused")
          return {
            state: "paused",
            task_id: result.task_id,
            message: "仅暂停，未交付。请告知用户已保留进度，等待继续。",
          };
        if (
          !["ready", "working", "ask_reuse", "choose_task"].includes(
            result.state,
          )
        )
          return result;
        s.project = result.project_id;
        s.role = result.role;
        s.enrolled = result.learning;
        s.step = 4;
        if (result.state === "working") {
          if (
            !/^task_[a-f0-9]+$/.test(result.task_id) ||
            !Array.isArray(result.skills)
          )
            throw Error("工作回执不完整");
          s.task = s.selectedTask = result.task_id;
          if (result.check) {
            const {run,count,checks,files,command} = result.check;
            if (!/^desktop_[a-f0-9]{32}$/.test(run)) throw Error("检查回执无效");
            s.capture = { task:s.task, count,checks,files,command,version:null,
              label:result.check.label, pending:new Set(),root:real,log:path.join(os.homedir(),".dsh","team-project-capture",run+".jsonl") };
            result.check = {files,command,checks, instruction:"前台 pwsh 在工作目录原样执行 command，修改前一次、完成后复测。记录已开启，直接 deliver，无需额外采集。HTTP 任务采用已发布技能时，空策略基线之后先原样写入并单独测试已发布版本，再决定是否需要修复。不要把两次修改合并。"};
          }
          s.auto.add(s.task);
          s.receipt = result.receipt;
          s.observed = 0;
          s.step = result.skills.length ? 4 : 5;
          sessions.set(session, s);
          const pauseArgs = {
            action: "pause",
            task_id: s.task,
            project_id: s.project,
            expected_account: s.account,
          };
          s.suspend = () =>
            tool.execute(
              {
                workspace,
                session: sha(session.id),
                data: JSON.stringify(pauseArgs),
              },
              { ...exec, signal: AbortSignal.timeout(12000) },
            );
          if (result.learning) {
            const file = path.join(
              process.env.DSH_HOME || path.join(os.homedir(), ".dsh"),
              "team-progress",
              sha(result.scope + s.task) + ".json",
            );
            let counts = {};
            try {
              const prior = JSON.parse(fs.readFileSync(file, "utf8"));
              for (const key of ["read", "write", "shell", "other"])
                if (
                  Number.isSafeInteger(prior.counts[key]) &&
                  prior.counts[key] >= 0
                )
                  counts[key] = prior.counts[key];
              result.resumed_at = prior.updated;
            } catch {}
            s.learning = { file, counts, task: s.task };
            checkpoint(s, "working");
            if (s.learning.unsaved)
              result.warning = "本地进度保存失败，平台任务保持开放。";
          }
        }
        return result;
      },
    ),
  );
}
