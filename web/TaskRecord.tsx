import { useState, type ReactNode } from "react";
import type { Row } from "./deskApi";
import "./taskRecord.css";

function jump(id: string) {
  const node = document.getElementById(id);
  node?.scrollIntoView({ block: "center" });
  node?.focus({ preventScroll: true });
}
export function TaskSummary({
  detail,
  label,
}: {
  detail: Row;
  label: (s: string) => string;
}) {
  const tr = detail.trace;
  const skills = detail.skills;
  const accepted = tr.acceptance?.status || "unverified";
  const failures = tr.events.filter(
    (e: Row) => e.exit_code != null && e.exit_code !== 0,
  ).length;
  return (
    <div className="task-summary">
      <h2>{tr.title}</h2>
      <dl>
        {[
          ["任务状态", detail.task_status || "legacy"],
          ["最终验收", accepted],
          ["知识沉淀", tr.status || "unverified"],
        ].map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd data-state={v}>{label(v)}</dd>
          </div>
        ))}
      </dl>
      <nav aria-label="任务记录定位">
        <button onClick={() => jump("task-events")}>
          执行证据 · {tr.events.length} 条
        </button>
        {detail.proposals.length > 0 && (
          <button onClick={() => jump("task-wiki")}>
            Wiki 修订 · {detail.proposals.length}
          </button>
        )}
        {!!(skills?.used.length || skills?.created.length) && (
          <button onClick={() => jump("task-skills")}>
            测试技能 {skills.used.length} 项 · 生成 {skills.created.length} 项
          </button>
        )}
      </nav>
      {failures > 0 && (
        <small>
          历史记录包含 {failures}{" "}
          次测试失败。最终验收单独核对最后一次补丁后的必测项。
        </small>
      )}
    </div>
  );
}

export function EventFilter({
  events,
  runs,
  children,
  desktop,
}: {
  events: Row[];
  runs?: Row[];
  children: (r: Row, i: number) => ReactNode;
  desktop: boolean;
}) {
  const [batch, setBatch] = useState("");
  const [scope, setScope] = useState("");
  const selected = batch !== "" ? runs?.[Number(batch)] : undefined;
  const indices = selected && new Set<number>(selected.event_indexes);
  const results = events
    .map((event, i) => ({ event, i }))
    .filter(
      ({ event, i }) =>
        !desktop ||
        ((!indices || indices.has(i)) &&
          (!scope ||
            (scope === "failed"
              ? event.exit_code != null && event.exit_code !== 0
              : event.kind === scope))),
    );
  return (
    <>
      {desktop && events.length > 0 && (
        <div className="task-filter">
          {!!runs?.length && (
            <select
              aria-label="执行批次"
              value={batch}
              onChange={(e) => setBatch(e.target.value)}
            >
              <option value="">全部执行批次</option>
              {runs.map((r, i) => (
                <option key={i} value={i}>
                  {r.run_id || "未标记批次"}
                </option>
              ))}
            </select>
          )}
          <select
            aria-label="证据类型"
            value={scope}
            onChange={(e) => setScope(e.target.value)}
          >
            <option value="">全部证据</option>
            <option value="test">全部测试</option>
            <option value="failed">失败测试</option>
            <option value="patch">代码变更</option>
          </select>
          <small role="status">
            显示 {results.length} / {events.length} 条 · 保留原序号
          </small>
          {(batch || scope) && (
            <button
              onClick={() => {
                setBatch("");
                setScope("");
              }}
            >
              重置筛选
            </button>
          )}
        </div>
      )}
      {results.length ? (
        results.map(({ event, i }) => children(event, i))
      ) : (
        <p className="empty">
          {events.length ? "没有符合筛选条件的证据" : "暂无记录"}
        </p>
      )}
    </>
  );
}
export function TaskSkills({
  skills,
  openRelease,
  openPage,
}: {
  openPage: (id: string) => void;
  skills?: Row;
  openRelease: (release: Row) => void;
}) {
  if (!skills || (!skills.created.length && !skills.used.length)) return null;
  function version(release: Row) {
    if (!release) return null;
    const name = `v${release.number}`;
    return release.available ? (
      <button onClick={() => openRelease(release)}>
        查看市场版本 {name}
        {release.current ? "" : "（历史）"}
      </button>
    ) : (
      <small>{name} · 市场不可用</small>
    );
  }
  return (
    <section>
      <h2 id="task-skills" tabIndex={-1}>
        技能发布与复用
      </h2>
      {skills.used.length > 0 && <h3>本任务测试过的版本</h3>}
      {skills.used.map((r: Row) => (
        <div className="row" key={r.candidate_id}>
          <span>
            {r.title}
            <small>
              测试通过 {r.passed} 次 · 失败 {r.failed} 次
            </small>
          </span>
          {version(r.release)}
        </div>
      ))}
      {skills.created.length > 0 && <h3>本任务生成的技能</h3>}
      {skills.created.map((r: Row) => {
        const stats = r.release?.feedback;
        const validation =
          r.eligible == null
            ? "待验证"
            : r.eligible
              ? "验证通过"
              : "验证未通过";
        const submission =
          r.submission === "pending"
            ? "市场待审核"
            : r.submission === "returned"
              ? "市场已退回"
              : r.submission === "published"
                ? "已发布"
                : "未提交市场";
        return (
          <div className="row" key={r.candidate_id}>
            <div className="min-w-0">
              {r.title}
              <small>
                {validation} · {submission}
              </small>
              {stats && (
                <small>
                  发布后有 {stats.tasks} 个任务复用 · 测试通过 {stats.passed} 次
                  · 失败 {stats.failed} 次
                </small>
              )}
              {r.sources.length > 0 && (
                <details>
                  <summary>来源 Wiki · {r.sources.length} 页</summary>
                  {r.sources.map((source: Row) => (
                    <small key={source.page_id}>
                      {source.current_title ? (
                        <button onClick={() => openPage(source.page_id)}>
                          {source.current_title} · 引用时 r{source.revision}
                        </button>
                      ) : (
                        "来源当前不可用"
                      )}
                    </small>
                  ))}
                </details>
              )}
            </div>
            {version(r.release)}
          </div>
        );
      })}
    </section>
  );
}
