import { useEffect, useState } from "react";

type Counts = { passed: number; failed: number; unverified: number };
type Report = {
  totals: Counts;
  pairs: { improved: number; regressed: number; unchanged: number };
  versions: (Counts & { id: string; title: string; number: number })[];
  tasks: {
    id: string;
    title: string;
    completed_at: string;
    verdict: keyof Counts;
    versions: string[];
  }[];
};
const labels = { passed: "通过", failed: "失败", unverified: "未验证" };
function counts(c: Counts) {
  const checked = c.passed + c.failed;
  return [
    c.passed + " 通过",
    c.failed + " 失败",
    c.unverified + " 未验证",
    checked
      ? "已验收通过率 " + Math.round((100 * c.passed) / checked) + "%"
      : "暂无完整验收",
  ].join(" · ");
}

export function WorkReview({
  pid,
  api,
  name,
  refreshKey,
}: {
  pid: string;
  api: (path: string) => Promise<Report>;
  name: string;
  refreshKey: unknown;
}) {
  const [report, set] = useState<Report>();
  const [version, choose] = useState("");
  const [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    api("/projects/" + pid + "/work-review")
      .then((r) => {
        if (live) {
          set(r);
          choose((old) => (r.versions.some((v) => v.id === old) ? old : ""));
        }
      })
      .catch((e) => {
        if (live) {
          set(undefined);
          fail(e.message);
        }
      });
    return () => {
      live = false;
    };
  }, [pid, api, refreshKey]);
  if (!report) return <section>{error || "正在读取工作验收记录…"}</section>;
  const tasks = report.tasks.filter(
    (t) => !version || t.versions.includes(version),
  );
  return (
    <section className="workReview">
      <h2>真实工作效果 · {name}</h2>
      <p>最近完成的 {report.tasks.length} 项工作（最多 100 项）</p>
      <strong>{counts(report.totals)}</strong>
      {!!tasks.length && (
        <div className="verdictBar" aria-hidden="true">
          {(["passed", "failed", "unverified"] as const).map((k) => (
            <span key={k} className={k} style={{ flex: report.totals[k] }} />
          ))}
        </div>
      )}
      {Object.values(report.pairs).some(Boolean) ? (
        <p>
          同一任务的同名检查，从首次基线到最终结果：{report.pairs.improved}{" "}
          项修复 · {report.pairs.regressed} 项退化 · {report.pairs.unchanged}{" "}
          项结果不变
        </p>
      ) : (
        <p>暂无可与最终结果对照的基线检查。</p>
      )}
      <p>
        按最后一次修改的必测项验收。缺少完整检查的任务不计入通过率。技能版本只关联最终检查记录，同一任务可能关联多个版本，无法据此判定技能带来的提升。
      </p>
      {!!report.versions.length && (
        <div className="deskFilters">
          <button
            className={!version ? "active" : ""}
            onClick={() => choose("")}
          >
            全部工作
          </button>
          {report.versions.map((v) => (
            <button
              key={v.id}
              onClick={() => choose(v.id)}
              className={version === v.id ? "active" : ""}
            >
              {v.title} v{v.number} · {counts(v)}
            </button>
          ))}
        </div>
      )}
      {!!tasks.length && (
        <details key={version} open={!!version}>
          <summary>查看任务与证据 · {tasks.length}</summary>
          {tasks.map((t) => (
            <a
              key={t.id}
              className="row"
              href={"/?project=" + encodeURIComponent(pid) + "&task=" + t.id}
            >
              {t.title}
              <small>
                {t.completed_at?.slice(0, 10)} · {labels[t.verdict]} →
              </small>
            </a>
          ))}
        </details>
      )}
    </section>
  );
}
