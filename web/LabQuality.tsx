import { useState } from "react";
import type { Row } from "./deskApi";
import { Advice } from "./LabPool";

export function LabQuality({ profiles }: { profiles: Row[] }) {
  const [name, choose] = useState("");
  return (
    <>
      <section className="panel">
        <h3>技能质量档案</h3>
        <p>
          团队版本按反馈统计。历史版本仅统计已贡献、能确认版本且仍获学习授权的测试。手工关联不计为技能使用。
        </p>
        {!profiles.length ? (
          <p>暂无可见的已发布版本或可归因测试。</p>
        ) : (
          <label>
            对照技能
            <select value={name} onChange={(e) => choose(e.target.value)}>
              <option value="">全部技能</option>
              {Array.from(new Set(profiles.map((p) => p.name))).map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
        )}
      </section>
      <div className="lab-grid">
        {profiles
          .filter((p) => !name || p.name === name)
          .map((p) => (
            <section className="panel" key={p.key}>
              <div className="lab-line">
                <small>
                  {p.source === "team" ? "团队资源" : "历史市场"} ·{" "}
                  {p.current ? "当前版本" : "历史版本"}
                  {p.restored ? " · 恢复发布" : ""}
                </small>
                <span className="lab-tag">v{p.version}</span>
              </div>
              <h3>{p.name}</h3>
              {p.source === "team" ? (
                <>
                  <strong>
                    报告使用 {p.feedback.used ?? 0}　有帮助{" "}
                    {p.feedback.helpful ?? 0}
                  </strong>
                  <p>
                    {p.manage
                      ? "错误 " +
                        (p.feedback.error ?? 0) +
                        "　缺失 " +
                        (p.feedback.missing ?? 0) +
                        "　建议 " +
                        (p.feedback.suggest ?? 0)
                      : "问题反馈仅负责人及维护者可见"}
                  </p>
                  <small>实测结果未知</small>
                </>
              ) : (
                <>
                  <strong>
                    {p.tasks} 项独立任务 · {p.checks} 次测试
                  </strong>
                  <p>
                    通过 {p.passed}　恢复 {p.recovered}　失败 {p.failed}
                  </p>
                  <small>仅统计已归因样本，整体覆盖率未知</small>
                </>
              )}
              <Advice value={p.advice} />
            </section>
          ))}
      </div>
    </>
  );
}
