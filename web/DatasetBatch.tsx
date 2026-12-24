import { useEffect, useState } from "react";
import { Play, Square } from "lucide-react";
import { api, type Row } from "./deskApi";

const states: Record<string, string> = {
  running: "运行中",
  complete: "已完成",
  interrupted: "已中断",
  stopped: "已停止",
};

export function DatasetBatch({
  path,
  data,
  skill,
  current,
}: {
  path: string;
  data: Row;
  skill: string;
  current: boolean;
}) {
  const [plan, set] = useState<Row>();
  const [version, choose] = useState(0);
  const [baseline, compare] = useState(0);
  const [selected, select] = useState("");
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [refresh, reload] = useState(0);
  const [changes, filter] = useState(false);
  const url = path + "/" + data.id + "/batches";
  useEffect(() => {
    if (busy) return;
    let live = true,
      timer: number;
    async function load() {
      try {
        const result = await api(
          url +
            "?" +
            new URLSearchParams({
              revision: String(data.revision),
              skill,
              selected,
            }),
        );
        if (!live) return;
        set(result);
        if (result.active?.status === "running")
          timer = window.setTimeout(load, 1000);
      } catch (e: any) {
        if (live) {
          fail(e.message);
          set(undefined);
        }
      }
    }
    void load();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [url, skill, data.revision, selected, busy, refresh]);
  const active = plan?.active;
  const running = active?.status === "running";
  const versions: Row[] = plan?.versions || [];
  const target = version || versions[0]?.version;
  const count = data.cases.length * (baseline ? 2 : 1);
  async function act(stop: boolean) {
    wait(true);
    fail("");
    try {
      if (stop) await api(url + "/" + active.id + "/stop", {});
      else {
        const targets = [target, baseline]
          .filter(Boolean)
          .map((v) => versions.find((t) => t.version === v));
        const saved = await api(url, {
          skill,
          revision: data.revision,
          engine: plan?.engine,
          targets,
        });
        select(saved.id);
        filter(false);
      }
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  const results: Row[] = plan?.results || [];
  const width = active?.targets.length || 1;
  const outcome = (i: number, j: number) => results[i * width + j];
  const differences = data.cases.filter((_: Row, i: number) => {
    const a = outcome(i, 0),
      b = outcome(i, 1);
    return a?.error || b?.error || (a && b && a.passed !== b.passed);
  }).length;
  return (
    <section className="ds-batch" aria-label="自动评测">
      <div className="ds-bar">
        <h3>自动评测</h3>
        <small>{plan?.engine || (plan ? "未配置模型" : "")}</small>
      </div>
      {error && (
        <div role="alert">
          {error}
          <button
            type="button"
            onClick={() => {
              fail("");
              reload(refresh + 1);
            }}
          >
            刷新
          </button>
        </div>
      )}
      {!plan && !error && <p>读取评测配置…</p>}
      {plan && (current || running) && (
        <>
          <div className="ds-bar">
            <label>
              评测版本{" "}
              <select
                aria-label="评测版本"
                disabled={busy || running}
                value={target}
                onChange={(e) => {
                  choose(+e.target.value);
                  if (+e.target.value === baseline) compare(0);
                }}
              >
                {versions.map((v) => (
                  <option key={v.version} value={v.version}>
                    v{v.version}
                  </option>
                ))}
              </select>
            </label>
            <label>
              对照版本{" "}
              <select
                aria-label="对照版本"
                disabled={busy || running}
                value={baseline}
                onChange={(e) => compare(+e.target.value)}
              >
                <option value={0}>不对照</option>
                {versions
                  .filter((v) => v.version !== target)
                  .map((v) => (
                    <option key={v.version} value={v.version}>
                      v{v.version}
                    </option>
                  ))}
              </select>
            </label>
            {!running ? (
              <button
                type="button"
                className="solid"
                disabled={busy || !plan.engine || !target}
                onClick={() => act(false)}
              >
                <Play />
                开始评测 · {count} 次调用
              </button>
            ) : (
              <button type="button" disabled={busy} onClick={() => act(true)}>
                <Square />
                停止评测
              </button>
            )}
          </div>
          <small>
            {plan.engine
              ? (plan.engine === "离线模拟"
                  ? "模拟输出仅供体验流程，不代表真实模型效果。"
                  : "运行会向上述模型发送 SKILL.md 和每条输入（含留出集），可能产生费用。") +
                "不发送预期答案，不执行脚本或附件。"
              : "请配置服务端 LLM_PROVIDER 和对应密钥并重启，或使用手工录入。"}
          </small>
        </>
      )}
      {active && (
        <>
          <div className="ds-bar">
            <select
              aria-label="自动评测记录"
              value={active.id}
              disabled={busy || running}
              onChange={(e) => {
                select(e.target.value);
                filter(false);
              }}
            >
              {plan!.history.map((r: Row) => (
                <option key={r.id} value={r.id}>
                  {r.created} ·{" "}
                  {r.targets.map((v: Row) => "v" + v.version).join(" 对照 ")} ·{" "}
                  {states[r.status]} · {r.actor}
                </option>
              ))}
            </select>
            <small role="status">
              {active.engine} · {results.length} / {width * data.cases.length}{" "}
              次
            </small>
          </div>
          {running && (
            <progress value={results.length} max={width * data.cases.length} />
          )}
          <div className="ds-grid">
            {active.targets.map((v: Row, j: number) => {
              const group = results.filter((_, i) => i % width === j);
              const passed = group.filter((r) => r.passed).length;
              const errors = group.filter((r) => r.error).length;
              return (
                <div key={v.version} className="ds-score">
                  <strong>
                    {j ? "对照" : "评测"} v{v.version} ·{" "}
                    {group.length === data.cases.length
                      ? Math.round((100 * passed) / data.cases.length) +
                        "% 通过"
                      : "尚未完成"}
                  </strong>
                  <br />
                  通过 {passed} / {data.cases.length} · 未通过{" "}
                  {group.length - passed - errors} · 异常 {errors}
                </div>
              );
            })}
          </div>
          {width === 2 && (
            <label>
              <input
                type="checkbox"
                checked={changes}
                onChange={(e) => filter(e.target.checked)}
              />{" "}
              只看结果变化和异常（{differences}）
            </label>
          )}
          {data.cases.map((c: Row, i: number) => {
            const a = outcome(i, 0),
              b = outcome(i, 1);
            const delta =
              width === 2 &&
              a &&
              b &&
              !a.error &&
              !b.error &&
              a.passed !== b.passed
                ? a.passed
                  ? "新增通过"
                  : "退化"
                : "";
            if (width === 2 && changes && !delta && !a?.error && !b?.error)
              return null;
            return (
              <details
                className="ds-case"
                key={active.id + i}
                open={i === 0 || !!delta}
              >
                <summary>
                  {c.name} · {c.split === "fixed" ? "固定" : "留出"}{" "}
                  {delta && (
                    <b className={a.passed ? "ds-ok" : "ds-no"}>{delta}</b>
                  )}{" "}
                  {active.targets.map((v: Row, j: number) => {
                    const r = outcome(i, j);
                    return (
                      <span
                        key={j}
                        className={!r ? "" : r.passed ? "ds-ok" : "ds-no"}
                      >
                        v{v.version}{" "}
                        {!r
                          ? running
                            ? "等待中"
                            : "未执行"
                          : r.error
                            ? "异常"
                            : r.passed
                              ? "通过"
                              : "未通过"}
                      </span>
                    );
                  })}
                </summary>
                <div className="ds-grid">
                  <div>
                    <small>输入</small>
                    <pre>{c.input}</pre>
                  </div>
                  <div>
                    <small>
                      预期 · {c.rule === "equals" ? "完全一致" : "包含文本"}
                    </small>
                    <pre>{c.expected}</pre>
                  </div>
                  {active.targets.map((v: Row, j: number) => {
                    const r = outcome(i, j);
                    return (
                      r && (
                        <div key={j}>
                          <small>
                            v{v.version} 实际输出 {r.model}
                          </small>
                          <pre>{r.error || r.output}</pre>
                        </div>
                      )
                    );
                  })}
                </div>
              </details>
            );
          })}
        </>
      )}
    </section>
  );
}
