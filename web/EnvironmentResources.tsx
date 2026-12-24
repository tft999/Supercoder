import { environmentChoice, previewChoice } from "./environmentChoice";
import { useSheet } from "./DeskFeedback";
import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";
import "./environmentResources.css";

const origins: Record<string, string> = {
  user: "个人默认",
  scoped: "原有环境范围",
  environment: "本环境固定",
  off: "本环境已关闭",
  none: "未启用",
};
const labels: Record<string, string> = {
  skill: "Skill",
  prompt: "Prompt",
  agent: "助手",
  mcp: "MCP 工具",
};

function describe(r?: Row) {
  if (!r) return "未启用";
  return (
    "v" +
    r.version +
    (r.origin ? " · " + origins[r.origin] : "") +
    (r.default ? " · 默认助手" : "") +
    (r.status === "unavailable"
      ? " · 依赖不可用"
      : r.status === "manual"
        ? " · 需手动连接"
        : "")
  );
}
function Impact({
  review,
  close,
  confirm,
}: {
  review: Row;
  close: () => void;
  confirm: () => void;
}) {
  const ref = useSheet(review.opener);
  const { name, mode, impact, environment } = review;
  return (
    <dialog
      className="ec-impact"
      ref={ref}
      onCancel={close}
      aria-label="核对环境变更"
    >
      <small>{environment} · 仅修改此环境</small>
      <h2>
        {name} ·{" "}
        {mode === "pin"
          ? "固定版本"
          : mode === "off"
            ? "本环境关闭"
            : "恢复继承"}
      </h2>
      <div className="ec-diff">
        {describe(impact.before)} → {describe(impact.after)}
      </div>
      <h3>助手影响 · {impact.agents.length}</h3>
      {impact.agents.map((a: Row, i: number) => (
        <div key={i}>
          <b>{(a.before || a.after).name}</b>
          <p>
            {describe(a.before)} → {describe(a.after)}
          </p>
          {a.before?.default && !a.after?.default && (
            <p role="alert">此环境的默认助手设置将被清除。</p>
          )}
          {a.before?.default &&
            a.after?.default &&
            a.after.status === "unavailable" && (
              <p role="alert">依赖不可用时将回退到通用助手。</p>
            )}
        </div>
      ))}
      {!impact.agents.length && <p>已启用助手的版本和可用状态不变。</p>}
      <div className="inline">
        <button onClick={close}>取消</button>
        <button className="solid" onClick={confirm}>
          确认变更
        </button>
      </div>
    </dialog>
  );
}
export function EnvironmentResources({
  id,
  environment,
  save,
}: {
  id: string;
  environment?: string;
  save: (path: string, data: Row) => void;
}) {
  const [review, setReview] = useState<Row>(),
    [busy, wait] = useState(false),
    [warning, warn] = useState(""),
    [kind, filter] = useState("");
  const endpoint = "/environments/" + encodeURIComponent(id) + "/resources";
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [q, query] = useState(""),
    [all, show] = useState(false);
  useEffect(() => {
    let live = true;
    api(endpoint)
      .then((result) => {
        if (live) set(result);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [endpoint]);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p>正在核对环境配置…</p>;
  const resources: Row[] = data.resources;
  const enabled = resources.filter(
    (r) => r.version && r.status !== "unavailable",
  );
  const items = resources.filter(
    (r) =>
      (!kind || r.kind === kind) &&
      (all || r.origin !== "none" || q.trim()) &&
      [r.name, r.owner, labels[r.kind]]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  async function change(r: Row, mode: string, version = 0) {
    const choice = environmentChoice(r, mode, version);
    if (!environment || !data?.change_preview) {
      save(endpoint, choice);
      return;
    }
    const opener = document.activeElement;
    wait(true);
    warn("");
    try {
      const { impact } = await previewChoice(endpoint, choice);
      setReview({ name: r.name, environment, mode, choice, impact, opener });
    } catch (e: any) {
      warn(e.message);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="panel env-resources">
      <div className="line">
        <h2>环境能力 · {enabled.length} 项已启用</h2>
        <button type="button" onClick={() => show(!all)}>
          {all ? "只看已配置" : "配置更多能力"}
        </button>
      </div>
      <p>
        这里的选择只影响当前环境。恢复继承后，按“我的能力”中的个人设置和使用范围生效。
      </p>
      {review && (
        <Impact
          review={review}
          close={() => setReview(undefined)}
          confirm={() => {
            setReview(undefined);
            save(endpoint, { ...review.choice, impact: review.impact });
          }}
        />
      )}
      {warning && (
        <p role="alert">
          {warning} <button onClick={() => location.reload()}>重新加载</button>
        </p>
      )}
      {environment && !data.change_preview && (
        <small>当前服务不支持变更预览，以下操作会直接生效。</small>
      )}
      <div className={environment ? "ec-filter" : undefined}>
        <input
          type="search"
          aria-label="筛选环境能力"
          placeholder="搜索可用能力、类型或来源空间"
          value={q}
          onChange={(e) => query(e.target.value)}
        />
        {environment && (
          <select
            aria-label="筛选能力类型"
            value={kind}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">全部类型</option>
            {Object.entries(labels).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        )}
      </div>
      {busy && <small role="status">正在核对助手与版本依赖…</small>}
      {!items.length && (
        <p>
          {q.trim() ? "没有匹配的能力。" : "暂无配置，可从可用能力中选择。"}
        </p>
      )}
      <fieldset disabled={busy}>
        {items.map((r) => (
          <div className="env-choice" key={r.resource_id}>
            <div>
              <a href={"#resources/" + r.resource_id}>{r.name}</a>{" "}
              {r.version ? "v" + r.version : ""}
              <small>
                {labels[r.kind]} · {r.owner} · {origins[r.origin]}
              </small>
              {r.status === "manual" && (
                <small>仅登记工具，连接需手动配置。</small>
              )}
              {r.status === "unavailable" && (
                <small role="alert">
                  助手不可用，请检查依赖权限、固定版本和环境关闭项。
                </small>
              )}
            </div>
            <div className="inline wrap">
              {r.version && r.version !== r.offered && r.override === null && (
                <button onClick={() => change(r, "pin", r.version)}>
                  保留 v{r.version}
                </button>
              )}
              {r.override !== r.offered && (
                <button onClick={() => change(r, "pin", r.offered)}>
                  固定 v{r.offered}
                </button>
              )}
              {r.override !== 0 && (
                <button onClick={() => change(r, "off")}>本环境关闭</button>
              )}
              {r.override !== null && (
                <button onClick={() => change(r, "inherit")}>恢复继承</button>
              )}
            </div>
          </div>
        ))}
      </fieldset>
    </section>
  );
}
