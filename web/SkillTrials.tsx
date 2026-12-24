import { useEffect,useState } from "react";
import { api, type Row } from "./deskApi";

const labels: Record<string, string> = {
  regressed: "发现退化",
  unchanged: "效果持平",
  improved: "有新增通过",
  incomplete: "待补证 · 部分用例执行异常",
  invalid: "证据无效 · 结果与清单不符",
  timeout: "待补证 · 运行超时",
  unavailable: "待补证 · 验证器不可用",
  pending: "等待结果 · 尚无完整证据",
};

function target(plan: Row) {
  return plan.draft_revision
    ? "待审修订 r" + plan.draft_revision
    : "v" + plan.version;
}

function TrialResult({ record }: { record: Row }) {
  const { plan, result: r } = record;
  const complete = r.status === "complete";
  const base = plan.baseline ? "baseline" : "none";
  function mark(v: boolean | null) {
    return v == null ? "缺证" : v ? "通过" : "未通过";
  }
  return (
    <article className="st-record">
      <strong
        className={
          !record.applicable || !complete || r.lost.length ? "sa-warning" : ""
        }
      >
        {!record.applicable
          ? "历史证据 · 已不适用"
          : labels[complete ? r.outcome : r.status]}
      </strong>
      <small>
        　{record.actor} · {record.created}{" "}
        {r.elapsed != null && " · " + r.elapsed + " 秒"}
      </small>
      {record.recheck?.length > 0 && (
        <p>需要复测 · {record.recheck.join("、")}</p>
      )}
      {complete && (
        <>
          <div className="st-scores">
            {["none", ...(plan.baseline ? ["baseline"] : []), "candidate"].map(
              (k) => (
                <div key={k}>
                  {k === "none"
                    ? "无 Skill"
                    : k === "baseline"
                      ? "基线 v" + plan.baseline
                      : target(plan)}
                  <b>
                    {r.scores[k]} / {r.rows.length}
                  </b>
                </div>
              ),
            )}
          </div>
          {plan.holdout > 0 && (
            <p>
              留出集通过 · 无 Skill{" "}
              {r.rows.slice(plan.fixed).filter((row: Row) => row.none).length}/
              {plan.holdout}
              {plan.baseline > 0 &&
                " · 基线 " +
                  r.rows.slice(plan.fixed).filter((row: Row) => row.baseline)
                    .length +
                  "/" +
                  plan.holdout}
              {" · 候选 " +
                r.rows.slice(plan.fixed).filter((row: Row) => row.candidate)
                  .length +
                "/" +
                plan.holdout}
            </p>
          )}
          <p>
            相对{plan.baseline ? " v" + plan.baseline : "无 Skill"}　新增通过{" "}
            {r.gained.length} 项　退化 {r.lost.length} 项
          </p>
        </>
      )}
      {r.rows && (
        <details>
          <summary>逐项证据 · {r.rows.length} 项</summary>
          <table>
            <thead>
              <tr>
                <th>用例</th>
                <th>无 Skill</th>
                {!!plan.baseline && <th>v{plan.baseline}</th>}
                <th>{target(plan)}</th>
                <th>变化</th>
              </tr>
            </thead>
            <tbody>
              {r.rows.map((item: Row, i: number) => (
                <tr key={i}>
                  <td>
                    {i < plan.fixed
                      ? (plan.fixed_labels?.[i] ?? "固定 " + (i + 1))
                      : "留出 " + (i - plan.fixed + 1)}
                  </td>
                  <td>{mark(item.none)}</td>
                  {!!plan.baseline && <td>{mark(item.baseline)}</td>}
                  <td>{mark(item.candidate)}</td>
                  <td>
                    {!complete
                      ? "待补证"
                      : item[base] === item.candidate
                        ? "持平"
                        : item.candidate
                          ? "新增通过"
                          : "退化"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
      <details>
        <summary>运行与版本标识</summary>
        <p>
          {plan.suite} · {plan.environment} · {plan.model} · {plan.protocol}
        </p>
        <code>
          {record.id}
          <br />
          {plan.release_id}
          <br />
          测试集 {plan.suite_digest}
          <br />
          {plan.baseline > 0 && (
            <>
              基线 {plan.digests.baseline}
              <br />
            </>
          )}
          候选 {plan.digests.candidate}
        </code>
      </details>
    </article>
  );
}

export function SkillTrials({
  sid,
  version,
  autoPreview=false,
  draftOnly = false,
  onRun,
}: {
  sid: string;
  version: number;
  draftOnly?: boolean;
  autoPreview?:boolean;
  onRun?: () => void;
}) {
  const [data, set] = useState<Row | null>(null);
  const [draft, choose] = useState(draftOnly);
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  async function load(next: boolean, run = false) {
    wait(true);
    fail("");
    try {
      const response = await api(
        "/skills/" + sid + "/versions/" + version + "/trials?draft=" + next,
        run ? { fingerprint: data?.fingerprint } : undefined,
      );
      set(response);
      choose(next);
      if (run) onRun?.();
    } catch (e: any) {
      set(null);
      choose(draftOnly);
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  useEffect(()=>{
    if(autoPreview) void load(false);
  },[autoPreview,sid,version]);
  const p = data?.plan;
  return (
    <section className="st-trials" aria-label="任务效果对照">
      <div className="sa-header">
        <strong>{draftOnly ? "待审修订任务对照" : "任务效果对照"}</strong>
        <button type="button" disabled={busy} onClick={() => load(draft)}>
          {data ? "刷新对照" : "查看评测计划"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">正在处理评测，请稍候…</p>}
      {!draftOnly && data?.can_draft && (
        <label>
          对照对象
          <select
            value={draft ? "draft" : "release"}
            disabled={busy}
            onChange={(e) => load(e.target.value === "draft")}
          >
            <option value="release">发布版 v{version}</option>
            <option value="draft">待审修订</option>
          </select>
        </label>
      )}
      {data?.reason && <p>{data.reason}。请联系管理员配置团队验证器。</p>}
      {p && (
        <>
          <p>
            无 Skill　{p.baseline > 0 && " / 基线 v" + p.baseline + "　"} /{" "}
            {target(p)}
            <br />
            {p.suite} · {p.environment} · {p.model}
            <br />
            固定 {p.fixed} 项 · 留出 {p.holdout} 项 · 共 {p.calls} 次验证器调用
            · 限时 {p.timeout} 秒
          </p>
          {!p.holdout && <p>本次仅有固定用例，未验证独立留出集。</p>}
          {data?.manage && (
            <button
              className="solid"
              type="button"
              disabled={busy}
              onClick={() => load(draft, true)}
            >
              确认并运行对照
            </button>
          )}
        </>
      )}
      {data?.history.length > 0 && (
        <>
          <TrialResult record={data!.history[0]} />
          {data!.history.length > 1 && (
            <details>
              <summary>过往运行 · 最多展示最近 10 次</summary>
              {data!.history.slice(1).map((r: Row) => (
                <TrialResult key={r.id} record={r} />
              ))}
            </details>
          )}
        </>
      )}
    </section>
  );
}
