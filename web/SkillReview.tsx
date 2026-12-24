import { useState } from "react";

type Row = Record<string, any>;
type Controls = {
  busy: boolean;
  run: (fn: () => Promise<any>) => void;
  api: (path: string, body: Row, method?: string) => Promise<any>;
  base: string;
  refresh: () => Promise<void>;
};

export function Options({
  value,
  change,
  available,
  disabled,
}: {
  value: Row;
  change: (value: Row) => void;
  available: boolean;
  disabled: boolean;
}) {
  return (
    <fieldset className="reviewOptions" disabled={disabled}>
      <legend>按需运行</legend>
      {[
        [
          "dynamic",
          "动态场景验证",
          available
            ? "根据候选技能构造新场景，每个场景分别运行基线和候选。生成器可产生额外费用。"
            : "未配置场景生成器，当前不可用。",
        ],
        [
          "repeat",
          "重复固定用例",
          "再执行一轮固定对照，检查两次结果是否一致。",
        ],
        [
          "agent",
          "Agent 评审建议",
          "向已配置的模型发送脱敏的候选正文、用例名称和通过情况，调用一次。",
        ],
      ].map(([key, title, description]) => (
        <div key={key}>
          <label>
            <input
              type="checkbox"
              checked={!!value[key]}
              disabled={key === "dynamic" && !available && !value.dynamic}
              onChange={(e) => change({ ...value, [key]: e.target.checked })}
            />
            <span>
              <strong>{title}</strong>
              <small>{description}</small>
            </span>
          </label>
          {key === "dynamic" && value.dynamic && (
            <label>
              场景数量
              <select
                value={value.scenarios}
                onChange={(e) =>
                  change({ ...value, scenarios: Number(e.target.value) })
                }
              >
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n} 个 · {2 * n} 次验证
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      ))}
    </fieldset>
  );
}

export function ReviewSettings({
  initial,
  available,
  controls: c,
}: {
  initial: Row;
  available: boolean;
  controls: Controls;
}) {
  const [options, set] = useState(initial);
  const changed = Object.keys(options).some((k) => options[k] !== initial[k]);
  return (
    <section>
      <h2>技能评估程序</h2>
      <p>
        新提案和后续演化默认使用此方案。固定用例始终成对执行。保存设置不会运行验证，每次确认前仍可调整。
      </p>
      <Options
        value={options}
        available={available}
        change={set}
        disabled={c.busy}
      />
      <button
        disabled={!changed || c.busy || (options.dynamic && !available)}
        className="primary"
        onClick={() =>
          c.run(async () => {
            await c.api(c.base + "/skill-review-settings", options, "PUT");
            await c.refresh();
          })
        }
      >
        {changed ? "保存为项目默认" : "已使用此方案"}
      </button>
    </section>
  );
}

const labels: Record<string, string> = {
  fixed: "固定用例",
  repeat: "重复验证",
  dynamic: "动态场景",
};
export function SkillReview({
  item: r,
  controls: c,
}: {
  item: Row;
  controls?: Controls;
}) {
  const [preview, setPreview] = useState<Row>();
  const [options, set] = useState<Row>({});
  const [comment, note] = useState("");
  const report = r.report;
  const pending = c && ["proposed", "reviewing"].includes(r.status);
  const path = c?.base + "/skills/" + r.id + "/validate";
  if (!report?.checks && !pending) return null;
  const count =
    r.cases.length * 2 * (options.repeat ? 2 : 1) +
    (options.dynamic ? options.scenarios * 2 : 0);
  const advice = report?.plan?.advice;
  return (
    <div className="skillReview">
      <strong>
        {r.baseline_id
          ? "演化审批 · 对照 " + r.baseline_id.slice(-6)
          : "首次提案 · 对照不加载技能"}
      </strong>
      {pending &&
        !report &&
        (!preview ? (
          <button
            onClick={() =>
              c.run(async () => {
                const p = (await c.api(path, { confirmed: false })).preview;
                setPreview(p);
                set(p.options);
              })
            }
            disabled={c.busy}
          >
            选择评估程序
          </button>
        ) : (
          <>
            <p>
              固定用例 {r.cases.length} 项 ·{" "}
              {preview.evaluator || "未配置验证器"}
            </p>
            <details>
              <summary>查看固定用例和版本摘要</summary>
              <p>{r.cases.join("、")}</p>
              <small>
                基线 {preview.baseline_digest}
                <br />
                候选 {preview.digest}
              </small>
            </details>
            {!preview.resume && (
              <>
                <Options
                  value={options}
                  available={preview.dynamic_available}
                  change={set}
                  disabled={c.busy}
                />
                <p>
                  预计调用验证器 <b>{count}</b> 次
                  {options.dynamic ? "，另调用场景生成器 1 次" : ""}
                  {options.agent ? "，另调用评审模型 1 次" : ""}
                  。实际费用由各程序决定。
                </p>
                {options.dynamic && (
                  <small>动态场景中丢失基线通过项将阻止批准。</small>
                )}
                {options.repeat && (
                  <small>任一固定用例重复结果不一致将阻止批准。</small>
                )}
              </>
            )}
            <button
              className="primary"
              disabled={
                c.busy ||
                (!preview.resume &&
                  (!preview.configured ||
                    (options.dynamic && !preview.dynamic_available)))
              }
              onClick={() =>
                c.run(async () => {
                  await c.api(path, { confirmed: true, options });
                  await c.refresh();
                })
              }
            >
              {preview.resume
                ? "恢复报告，不重新执行"
                : c.busy
                  ? "正在验证…"
                  : "确认运行并生成报告"}
            </button>
          </>
        ))}
      {report?.checks && (
        <>
          <h3>
            {report.recommendation} · 固定用例 {report.before} → {report.after}{" "}
            / {r.cases.length}
          </h3>
          {report.reasons.map((s: string) => (
            <p key={s}>{s}</p>
          ))}
          <small>
            规则判定 · 历史最佳对照 {report.best} · 验证任务 {report.task_id}
          </small>
          {Object.entries(labels).map(([k, label]) => {
            const rows: Row[] = report.checks[k] || [];
            if (!rows.length) return <small key={k}>{label} · 未选择</small>;
            return (
              <details key={k}>
                <summary>
                  {label} · 通过 {rows.filter((x) => x.baseline).length} →{" "}
                  {rows.filter((x) => x.candidate).length} / {rows.length}
                </summary>
                {rows.map((row, i) => (
                  <details key={row.case}>
                    <summary>
                      {i + 1}. {row.case}　{row.baseline ? "通过" : "失败"} →{" "}
                      {row.candidate ? "通过" : "失败"}
                    </summary>
                    {["baseline", "candidate"].map((arm) => (
                      <div key={arm}>
                        <small>
                          {arm === "baseline" ? "基线" : "候选"} ·{" "}
                          {row[arm + "_evidence"]}
                        </small>
                        <pre>
                          {row[arm + "_detail"] || "验证器仅返回退出码"}
                        </pre>
                      </div>
                    ))}
                  </details>
                ))}
              </details>
            );
          })}
          {advice ? (
            <div>
              <strong>Agent 建议 · 仅供参考</strong>
              <p>{advice.error || advice.suggestion}</p>
              {advice.ref && (
                <small>
                  依据 {advice.ref} · {advice.case}
                </small>
              )}
            </div>
          ) : (
            <small>Agent 评审 · 未选择</small>
          )}
          {pending && (
            <>
              <textarea
                placeholder="审批意见或修改建议"
                aria-label="审批意见"
                value={comment}
                onChange={(e) => note(e.target.value)}
              />
              <div className="reviewDecisions">
                {["accept", "reject"].map((action) => (
                  <button
                    key={action}
                    className={action === "accept" ? "primary" : ""}
                    disabled={
                      c.busy || (action === "accept" && !report.eligible)
                    }
                    onClick={() =>
                      c.run(async () => {
                        await c.api("/candidates/" + r.id + "/review", {
                          action,
                          comment,
                          reviewer: "",
                          validation_task_id: report.task_id,
                        });
                        await c.refresh();
                      })
                    }
                  >
                    {action === "accept" ? "批准并在项目启用" : "退回提案"}
                  </button>
                ))}
              </div>
            </>
          )}
          {!pending && r.reviewed_by && (
            <small>
              审核人 {r.reviewed_by} · {r.review_comment || "无附加意见"}
            </small>
          )}
        </>
      )}
    </div>
  );
}
