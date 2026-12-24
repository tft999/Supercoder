import { SkillTrials } from "./SkillTrials";
import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";
import "./skillGovernance.css";

const advice: Record<string, string> = {
  accept: "证据通过",
  reject: "建议退回",
  defer: "待补证",
};
const states: Record<string, string> = {
  pending: "待审核",
  draft: "修订中",
  rejected: "已退回",
  idle: "无待审修订",
};
const outcomes: Record<string, string> = {
  improved: "有新增通过",
  unchanged: "效果持平",
  regressed: "发现退化",
};
const checks: Record<string, string> = {
  passed: "通过",
  failed: "未通过",
  pending: "待检查",
  changed: "包已变化",
  outdated: "已过期",
  unconfigured: "未设置",
};

function Lineage({ report: g, draft }: { report: Row; draft: boolean }) {
  const agents: Row[] = g.impact?.agents || [];
  const selected = draft ? "待审 r" + g.lifecycle.revision : "v" + g.version;
  return (
    <div className="gv-flow" aria-label="版本来源与依赖">
      <div>
        {g.template && (
          <span>
            {g.template.unavailable ? "模板不可用" : g.template.release}
          </span>
        )}
        {g.restored_from && <span>恢复自 v{g.restored_from}</span>}
        {draft && g.version > 0 && <span>基线 v{g.version}</span>}
        {!g.template && !g.restored_from && (!draft || !g.version) && (
          <span>未记录上游来源</span>
        )}
      </div>
      <b aria-hidden="true">→</b>
      <strong>{selected}</strong>
      <b aria-hidden="true">→</b>
      <div>
        {g.contract && (
          <span>
            {draft ? "沿用规则" : "内容契约"} r{g.contract} · {checks[g.health]}
          </span>
        )}
        {g.run && (
          <span>
            {g.recheck?.length ? "需复测" : "任务对照"} · {g.run}
          </span>
        )}
        {!draft &&
          agents
            .filter((a) => a.pinned === g.version)
            .map((a) => (
              <span key={a.name}>
                助手 · {a.name} v{a.version}
              </span>
            ))}
        {!g.contract && !g.run && (draft || !g.impact?.target_agents) && (
          <span>暂无可见关联记录</span>
        )}
      </div>
    </div>
  );
}

function Report({ report: g, draft }: { report: Row; draft: boolean }) {
  const l = g.lifecycle;
  const impact = g.impact;
  return (
    <>
      <p>
        {l.current
          ? "团队 v" + l.current
          : l.publication === "retired"
            ? "已停发"
            : "尚未发布"}{" "}
        · {l.listed ? "市场 v" + l.listed : "未上架"}
        {l.state && " · " + states[l.state]}
      </p>
      <div className="gv-verdict" data-decision={g.advice}>
        <strong>{advice[g.advice]}</strong>
        {g.outcome && <span>任务效果 · {outcomes[g.outcome]}</span>}
        <ul>
          {g.reasons.map((r: string) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        {!!g.failed_rules?.length && (
          <p>待审内容未通过规则 {g.failed_rules.join("、")}</p>
        )}
      </div>
      <Lineage report={g} draft={draft} />
      {impact && (
        <>
          {g.restore && (
            <p>
              <strong>恢复影响预览</strong>　将以 v{g.version} 的正文和附件发布
              v{g.next_version}。新版本需要独立验证，历史成绩不会继承。
            </p>
          )}
          {(draft || g.restore) && (
            <>
              <p>
                现有 {impact.people} 人的版本选择、{impact.pins} 个环境固定项、
                {impact.agents.length}{" "}
                个本空间助手的依赖版本保持不变。市场版不会同步更新。
              </p>
              {impact.pending_market && (
                <p className="sa-warning">本次发布会撤销正在进行的市场审核。</p>
              )}
              {impact.agents.length > 0 && (
                <details>
                  <summary>本空间当前助手的固定版本</summary>
                  {impact.agents.map((a: Row) => (
                    <p key={a.name}>
                      {a.name} v{a.version} → Skill v{a.pinned}
                    </p>
                  ))}
                </details>
              )}
            </>
          )}
        </>
      )}
      <small>
        仅供人工审核参考。
        {draft && g.version > 0
          ? "待审内容按现有规则重新检查，任务结果仅适用于本次修订。"
          : ""}
      </small>
    </>
  );
}

export function SkillGovernance({
  detail,
  version = 0,
  draft = false,
}: {
  detail: Row;
  version?: number;
  draft?: boolean;
}) {
  const [data, set] = useState<Row | null>(null);
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [refresh, load] = useState(draft ? 1 : 0);
  const path =
    "/skills/" +
    detail.id +
    "/governance?version=" +
    version +
    "&revision=" +
    detail.revision +
    "&draft=" +
    draft;
  useEffect(() => {
    if (!refresh) return;
    let active = true;
    set(null);
    wait(true);
    fail("");
    api(path)
      .then((result) => {
        if (active) set(result);
      })
      .catch((e) => {
        if (active) fail(e.message);
      })
      .finally(() => {
        if (active) wait(false);
      });
    return () => {
      active = false;
    };
  }, [path, refresh]);
  const preview =
    !draft &&
    detail.state === "idle" &&
    version !== detail.version &&
    detail.events;
  return (
    <section
      className="sa-panel gv-panel"
      aria-label={draft ? "发布前质量报告" : "版本治理 v" + version}
    >
      <div className="sa-header">
        <strong>{draft ? "发布前质量报告" : "版本治理"}</strong>
        <button
          type="button"
          disabled={busy}
          onClick={() => load((n) => n + 1)}
        >
          {busy
            ? "正在核对…"
            : data
              ? "刷新报告"
              : preview
                ? "查看恢复影响"
                : "查看质量报告"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data && <Report report={data} draft={draft} />}
      {draft && detail.version > 0 && !error && (
        <SkillTrials
          sid={detail.id}
          version={detail.version}
          draftOnly
          onRun={() => load((n) => n + 1)}
        />
      )}
    </section>
  );
}
