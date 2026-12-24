import { SkillTrials } from "./SkillTrials";
import { useState } from "react";
import { api, type Row } from "./deskApi";
import "./skillAssessment.css";

const states: Record<string, string> = {
  unconfigured: "未设置契约",
  pending: "待检查",
  passed: "内容检查通过",
  failed: "内容检查未通过",
  changed: "发布包已变化，请重新冻结契约",
  outdated: "证据需更新，请重新检查",
};

type Rule = { path: string; op: string; text: string };
const blank = (): Rule => ({ path: "SKILL.md", op: "contains", text: "" });

function Evidence({ contract }: { contract: Row }) {
  return (
    <>
      <p>
        契约 r{contract.revision} · {contract.actor} 冻结于 {contract.created}
      </p>
      <ol>
        {contract.rules.map((r: Rule, i: number) => (
          <li key={i}>
            <code>{r.path}</code>{" "}
            {r.op === "contains" ? "必须包含" : "不得包含"}「{r.text}」
          </li>
        ))}
      </ol>
      {contract.runs.map((run: Row, index: number) => (
        <details key={run.id} open={index === 0}>
          <summary>
            {run.created} · {run.actor} · 通过{" "}
            {run.evidence.filter((e: Row) => e.passed).length}/
            {contract.rules.length} 项
          </summary>
          <ol>
            {run.evidence.map((e: Row, i: number) => (
              <li key={i}>
                {e.passed ? "通过" : "未通过"} · {contract.rules[i]?.path} ·{" "}
                {e.line ? "首次匹配在第 " + e.line + " 行" : "未匹配"}
              </li>
            ))}
          </ol>
          <small>
            {run.verifier} · {run.id}
          </small>
        </details>
      ))}
      <details>
        <summary>契约与发布包标识</summary>
        <code>
          {contract.id}
          <br />
          SHA-256 {contract.digest}
        </code>
      </details>
    </>
  );
}

export function SkillAssessment({
  sid,
  version,
}: {
  sid: string;
  version: Row;
}) {
  const [data, setData] = useState<Row | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [rules, edit] = useState<Rule[] | null>(null);
  const current = data?.history[0];
  const paths = ["SKILL.md", ...Object.keys(version.files || {})];

  async function request(action = "") {
    setBusy(true);
    setError("");
    try {
      const result = await api(
        "/skills/" +
          sid +
          "/versions/" +
          version.version +
          "/assessment" +
          action,
        action
          ? {
              digest: data?.digest,
              revision: current?.revision || 0,
              ...(action === "/contract" ? { rules } : {}),
            }
          : undefined,
      );
      setData(result);
      edit(null);
    } catch (e: any) {
      if ([403, 404, 409].includes(e.status)) {
        setData(null);
        edit(null);
      }
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="sa-panel"
      aria-label={"v" + version.version + " 质量评估"}
    >
      <div className="sa-header">
        <strong>版本质量</strong>
        {data && (
          <span data-health={data.health} role="status">
            {states[data.health]}
          </span>
        )}
        {!rules && (
          <button type="button" disabled={busy} onClick={() => request()}>
            {data ? "刷新评估" : "查看质量评估"}
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <p>
            内容检查只验证发布包文本。下方可单独评测任务效果，结果不影响发布和启用。
          </p>
          {data.open_errors > 0 && (
            <p className="sa-warning">
              本版本有 {data.open_errors} 条未关闭的错误反馈，请核对。
            </p>
          )}
          <details>
            <summary>
              版本溯源 ·{" "}
              {data.restored_from && "由 v" + data.restored_from + " 恢复 → "}v
              {data.version} · {data.publisher} 发布
            </summary>
            <p>团队 Skill · {data.published}</p>
            <code>
              {data.release_id}
              <br />
              SHA-256 {data.digest}
            </code>
          </details>
          {current && <Evidence contract={current} />}
          {data.manage && !rules && (
            <div className="sa-actions">
              <button
                type="button"
                disabled={busy}
                onClick={() => edit(current?.rules || [blank()])}
              >
                {current ? "修订契约" : "设置评估契约"}
              </button>
              {current && data.health !== "changed" && (
                <button
                  className="solid"
                  type="button"
                  disabled={busy}
                  onClick={() => request("/run")}
                >
                  运行内容检查
                </button>
              )}
            </div>
          )}
          {rules && (
            <div className="sa-editor">
              <p>
                每项必测，区分大小写，忽略输入首尾空白。契约和结果对空间成员可见，请勿填写敏感内容。
              </p>
              {rules.map((r, i) => {
                const change = (patch: Partial<Rule>) =>
                  edit(
                    rules.map((item, j) =>
                      i === j ? { ...item, ...patch } : item,
                    ),
                  );
                return (
                  <div className="sa-rule" key={i}>
                    <select
                      aria-label={"检查文件 " + (i + 1)}
                      value={r.path}
                      disabled={busy}
                      onChange={(e) => change({ path: e.target.value })}
                    >
                      {!paths.includes(r.path) && (
                        <option disabled value={r.path}>
                          文件已失效
                        </option>
                      )}
                      {paths.map((p) => (
                        <option key={p}>{p}</option>
                      ))}
                    </select>
                    <select
                      aria-label={"检查条件 " + (i + 1)}
                      value={r.op}
                      disabled={busy}
                      onChange={(e) => change({ op: e.target.value })}
                    >
                      <option value="contains">必须包含</option>
                      <option value="excludes">不得包含</option>
                    </select>
                    <input
                      aria-label={"检查文本 " + (i + 1)}
                      maxLength={200}
                      disabled={busy}
                      placeholder="输入要检查的文本"
                      value={r.text}
                      onChange={(e) => change({ text: e.target.value })}
                    />
                    <button
                      type="button"
                      disabled={busy || rules.length === 1}
                      onClick={() => edit(rules.filter((_, j) => i !== j))}
                    >
                      移除
                    </button>
                  </div>
                );
              })}
              <div className="sa-actions">
                <button
                  type="button"
                  disabled={busy || rules.length >= 16}
                  onClick={() => edit([...rules, blank()])}
                >
                  添加规则
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => edit(null)}
                >
                  取消编辑
                </button>
                <button
                  type="button"
                  className="solid"
                  disabled={
                    busy ||
                    rules.some((r) => !r.text.trim() || !paths.includes(r.path))
                  }
                  onClick={() => request("/contract")}
                >
                  冻结契约 r{(current?.revision || 0) + 1}
                </button>
              </div>
            </div>
          )}
          {data.history.length > 1 && (
            <details>
              <summary>历史契约</summary>
              {data.history.slice(1).map((c: Row) => (
                <Evidence key={c.id} contract={c} />
              ))}
            </details>
          )}
          {current && (
            <small>展示最近 10 份契约，每份最多展示最近 10 次检查。</small>
          )}
          <SkillTrials sid={sid} version={version.version} />
        </>
      )}
    </section>
  );
}
