import React, { useEffect, useState } from "react";
type Row = Record<string, any>;
const labels: Record<string, string> = {
  working: "工作中",
  queued: "等待整理",
  wiki: "生成 Wiki 草稿",
  review: "待审核 Wiki",
  proposing: "生成技能提案",
  validating: "独立验证中",
  reports: "报告已生成",
  closed: "已结束",
  failed: "处理暂停",
};
export function Learning({
  base,
  api,
  owner,
  compact = false,
}: {
  base: string;
  api: (path: string, data?: Row) => Promise<any>;
  owner: boolean;
  compact?: boolean;
}) {
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [suite, setSuite] = useState(""),
    [profile, selectProfile] = useState("default"),
    [cases, change] = useState(""),
    [busy, lock] = useState(false);
  const path = base + "/learning";
  useEffect(() => {
    let live = true;
    async function refresh() {
      try {
        const res = await api(path);
        if (live) {
          set(res);
          fail("");
        }
      } catch (e) {
        if (live) fail(String(e));
      }
    }
    refresh();
    const timer = setInterval(refresh, 8000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [path]);
  async function update(body: Row, suffix = "") {
    lock(true);
    try {
      set(
        await api(
          suffix === "agent" ? base + "/skill-learning" : path + suffix,
          body,
        ),
      );
      fail("");
    } catch (e) {
      fail(String(e));
    } finally {
      lock(false);
    }
  }
  const jobs = (data?.jobs || []).filter(
    (j: Row) => !compact || ["failed", "review", "reports"].includes(j.state),
  );
  if (compact && !jobs.length) return null;
  const agent = data?.skill_wiki;
  return (
    <>
      {!compact && agent && (
        <section>
          <h2>
            Skill Wiki 自主维护{" "}
            <em>
              {agent.paused
                ? "授权人已变更"
                : agent.enabled
                  ? "运行中"
                  : "未启用"}
            </em>
          </h2>
          <p>
            只整理已交付工作中明确关联技能版本的检查回执。仅启用、检索或引用技能不会触发学习。模型按技能合并获授权项目的经验、反例和适用边界，生成待审修订。通过后可用于后续技能提案。
          </p>
          {agent.enabled ? (
            <>
              <p>
                按检查记录计数。未通过输出校验的批次将自动重试，已发出的请求无法撤回。
              </p>
              {!agent.skills.length && <p>等待符合条件的技能使用记录。</p>}
              {agent.skills.map((r: Row) => (
                <a
                  className="row"
                  key={r.skill_id}
                  href={"/?tab=space&view=Skill%20Wiki&skill=" + r.skill_id}
                >
                  <span>
                    {r.title}
                    <small>
                      {" "}
                      已收录 {r.total} · 待审 {r.pending} · 已通过 {r.approved}{" "}
                      · 已退回 {r.rejected} · 待重试 {r.failed}
                    </small>
                  </span>
                </a>
              ))}
              {owner && (
                <button
                  disabled={busy}
                  onClick={() => update({ enabled: false }, "agent")}
                >
                  停止技能维护并撤销未审草稿
                </button>
              )}
            </>
          ) : (
            owner && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  update(
                    {
                      enabled: true,
                      include_history: new FormData(e.currentTarget).has(
                        "history",
                      ),
                    },
                    "agent",
                  );
                }}
              >
                <label className="shareCheck">
                  <input type="checkbox" name="history" />
                  同时处理此前的技能检查回执（默认只处理启用后新建的任务）
                </label>
                <label className="shareCheck">
                  <input type="checkbox" required />
                  允许将检查内容经脱敏后发送到配置的模型，跨项目归纳，并将草稿交给管理员审核。审核通过的结论对团队可见。
                </label>
                <button className="primary" disabled={busy}>
                  启用 Skill Wiki 自主维护
                </button>
              </form>
            )
          )}
        </section>
      )}
      <section>
        <h2>
          后台学习{" "}
          <em>{data ? (data.enabled ? "已启用" : "未启用") : "读取中"}</em>
        </h2>
        {!compact && (
          <p>
            仅处理启用后新建的工作任务。任务完成后，平台将任务摘要、工具类别计数、已归档证据、相关团队
            Wiki 与技能交给配置的模型，生成待审
            Wiki。批准后，平台按所选用例生成技能提案并独立验证。公开范围由负责人确认，上架仍需管理员审批。
          </p>
        )}
        {error && <p role="alert">{error}</p>}
        {data && owner && !data.enabled && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              update({
                enabled: true, profile,
                suite: profile==="default"?suite:"",
                check_files: profile==="default" && suite ? String(form.get("files")||"").split("\n").map(v=>v.trim()).filter(Boolean):[],
                method_title: String(form.get("method_title") || ""),
                capture_tests: form.has("capture_tests"),
                auto_wiki: form.has("auto_wiki"),
                auto_submit: form.has("auto_submit"),
                auto_upgrade: form.has("auto_upgrade"),
                skill_learning: form.has("skill_learning"),
                cases: cases
                  .split("\n")
                  .map((s) => s.trim())
                  .filter(Boolean),
              });
            }}
          >
            <label>项目验证方案
              <select value={profile} onChange={e => {selectProfile(e.target.value);change("")}}>
                <option value="default">服务默认 · 可仅整理 Wiki</option>
                <option value="http">软件工程 · HTTP 客户端（6 项）</option>
                <option value="offer">人事 · 录用函</option>
              </select>
            </label>
            {profile==="default" && <fieldset>
              <legend>日常编程</legend>
              <label>工作区测试
                <select value={suite} onChange={e=>setSuite(e.target.value)}>
                  <option value="">沿用日常工作方式，仅记录交付摘要和工具次数</option>
                  <option value="pytest">Python · python -m pytest -q</option>
                  <option value="npm">Node.js · npm test</option>
                  <option value="go">Go · go test ./...</option>
                </select>
              </label>
              {suite && <label>记录工具成败、测试退出码及以下文件的合并摘要。每行一个始终存在的相对路径，最多 30 个，不上传文件或终端输出。
                <textarea required name="files" placeholder="src/main.py" rows={3}/>
              </label>}
            </fieldset>}
            {profile === "http" && <fieldset>
              <legend>日常编程 · 只处理新任务</legend>
              <label>共享技能名称<input name="method_title" required maxLength={100} defaultValue="HTTP 客户端策略" /></label>
              <label className="shareCheck"><input name="capture_tests" type="checkbox" />记录前台 python check.py 检查的退出码、工具成败及 policy.json 摘要，不上传文件或终端输出。仅用于包含这两个文件的目录。</label>
              <label className="shareCheck"><input name="auto_upgrade" type="checkbox" />新任务自动启用并跟随市场唯一同名技能的已批准版本，仅使用方法。</label>
              <label className="shareCheck"><input name="auto_submit" type="checkbox" />同名 HTTP 策略通过独立验证后自动送管理员审核。送审包含项目名称、作者、技能正文、说明和报告，不附项目 Wiki 或 Raw。</label>
            </fieldset>}
            {!data.skill_wiki?.enabled && <label className="shareCheck"><input name="skill_learning" type="checkbox"/>同时启用 Skill Wiki。允许将新任务的脱敏技能检查发给模型跨项目归纳，管理员审核后对团队可见。此授权独立停止。</label>}
            <label className="shareCheck"><input name="auto_wiki" type="checkbox"/>自动收录成功交付且仅引用本任务证据的新 Wiki 页。缺少完整验收回执时标为「待验证」。检查失败、其他警告或修改已有页面仍需审核。</label>
            {profile !== "default" ? <p>{data.profiles?.[profile]?.join(" · ")}</p> : data.available ? (
              <>
                <label>
                  独立验证用例（每行一条，留空仅整理 Wiki）
                  <textarea
                    value={cases}
                    onChange={(e) => change(e.target.value)}
                    rows={4}
                  />
                </label>
                {data.defaults.length > 0 && (
                  <button
                    type="button"
                    onClick={() => change(data.defaults.join("\n"))}
                  >
                    填入验证器用例
                  </button>
                )}
              </>
            ) : (
              <p>尚未配置验证器，仅可整理 Wiki。</p>
            )}
            <label>
              <input type="checkbox" required />
              授权后台将上述项目资料发送给配置的模型，允许自动运行所选验证用例
            </label>
            <button disabled={busy}>启用后台学习</button>
          </form>
        )}
        {data?.enabled && (
          <>
            {!compact && (
              <p>
                {data.policy?.method_title && <strong>{data.policy.method_title} · </strong>}
                {data.check && "自动记录测试 · "}
                {data.policy?.auto_wiki && "新页自动收录 · "}
                {data.policy?.auto_upgrade && "跟随发布 · "}
                {data.policy?.auto_submit && "验证通过自动送审 · "}
                {data.cases.length ? data.cases.join(" · ") : "仅整理 Wiki"}
              </p>
            )}
            {owner && !compact && (
              <>
                <p>
                  停止后不会再处理本批任务，已发出的请求无法撤回。重新开启仅适用于新任务。
                </p>
                <button
                  disabled={busy}
                  onClick={() => update({ enabled: false })}
                >
                  停止后续处理
                </button>
              </>
            )}
            {!data.jobs.length && <p>等待新任务。历史任务不会补传。</p>}
            {jobs.map((j: Row) => (
              <div className="row" key={j.task_id}>
                <a
                  href={
                    "?project=" + base.split("/").pop() + "&task=" + j.task_id
                  }
                >
                  {j.title}
                </a>
                <em>{labels[j.state]}</em> {j.message}
                {j.state === "reports" && (
                  <a href={"?project=" + base.split("/").pop() + "&tab=skills"}>
                    查看技能库
                  </a>
                )}
                {owner && j.state === "failed" && (
                  <button
                    disabled={busy}
                    onClick={() => update({}, "/" + j.task_id + "/retry")}
                  >
                    重试
                  </button>
                )}
              </div>
            ))}
          </>
        )}
      </section>
    </>
  );
}
