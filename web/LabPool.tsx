import { LabDraft } from "./LabDraft";
import { useState } from "react";
import { api, type Row } from "./deskApi";
import type { LabProps } from "./SpaceLab";

const labels: Record<string, string> = {
  passed: "测试通过",
  failed: "失败反例",
  recovered: "失败后恢复",
  unverified: "未核验",
};
export function Advice({ value }: { value: Row }) {
  return (
    <div className="lab-inset">
      <strong>
        {value.action} · {value.label}
      </strong>
      <p>{value.reason}</p>
    </div>
  );
}
export function LabPool({ data, url, save }: LabProps) {
  const [scope, pick] = useState("*"),
    [q, search] = useState(""),
    [report, show] = useState<Row>(),
    [error, fail] = useState("");
  const groups = data.groups.filter(
    (g: Row) =>
      (scope === "*" || scope === g.destination) &&
      g.topic.toLowerCase().includes(q.trim().toLowerCase()),
  );
  const projects = data.projects.filter((p: Row) =>
    data.destinations.includes(p.id),
  );
  async function distill(key: string) {
    fail("");
    show(undefined);
    try {
      show({ key, ...(await api(url + "/distill", { key })) });
    } catch (e: any) {
      fail(e.message);
    }
  }
  return (
    <>
      <section className="panel">
        <h3>团队贡献池</h3>
        <p>
          同一范围和目标版本内按相近意图归组。同一任务只计一次，优先保留失败。区间测试不能证明整项任务通过。
        </p>
        <div className="lab-grid">
          <label>
            贡献范围
            <select value={scope} onChange={(e) => pick(e.target.value)}>
              <option value="*">全部范围</option>
              <option value="">空间公共</option>
              {projects.map((p: Row) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            搜索主题
            <input
              value={q}
              placeholder="输入意图关键词"
              onChange={(e) => search(e.target.value)}
            />
          </label>
        </div>
        {!groups.length && <p>没有匹配的已确认贡献。</p>}
        {error && <p role="alert">{error}</p>}
      </section>
      {groups.map((g: Row) => {
        const target = data.targets?.find((t: Row) => t.key === g.target);
        return (
          <section className="panel" key={g.key}>
            <div className="lab-line">
              <h3>{g.topic}</h3>
              <span className="lab-tag">
                {projects.find((p: Row) => p.id === g.destination)?.name ??
                  "空间公共"}
              </span>
            </div>
            {g.target && (
              <p>
                建议关联 ·{" "}
                {target
                  ? target.name + " v" + target.version
                  : "原版本已变更，请复核"}
              </p>
            )}
            <p>
              {g.members} 位成员 · {g.tasks} 项独立任务 · {g.count} 个原子
            </p>
            <p>
              <span className="lab-good">{g.passed} 项通过</span>　
              <span className="lab-bad">{g.failed} 项失败</span>　{g.unknown}{" "}
              项未核验
            </p>
            {g.advice && <Advice value={g.advice} />}
            {g.items && (
              <>
                <details>
                  <summary>查看贡献明细</summary>
                  {g.items.map((r: Row) => (
                    <div className="lab-item" key={r.ref}>
                      <small>
                        {r.ref} · {r.topic} · {labels[r.result]}
                      </small>
                      {r.method}
                      <small>条件 · {r.condition || "未说明"}</small>
                    </div>
                  ))}
                </details>
                <button onClick={() => distill(g.key)}>定向蒸馏</button>
              </>
            )}
            {report && report.key === g.key && (
              <div className="lab-inset">
                <h3>方法摘要 · {report.topic}</h3>
                <p>{report.note}</p>
                {report.lines.map((line: Row) => (
                  <div className="lab-item" key={line.refs[0]}>
                    <strong
                      className={line.result === "failed" ? "lab-bad" : ""}
                    >
                      {labels[line.result]}
                    </strong>{" "}
                    · {line.condition || "条件待补充"}
                    <p>{line.method}</p>
                    <small>对应原子 · {line.refs.join("、")}</small>
                  </div>
                ))}
              </div>
            )}
            {g.items && <LabDraft {...{ data, url, save }} group={g} />}
          </section>
        );
      })}
    </>
  );
}
