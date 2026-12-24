import { useState } from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { Blocks, BookOpen, Download, Search, ArrowUpRight } from "lucide-react";
import "./skills.css";
import {SkillReview} from "./SkillReview";

type Row = Record<string, any>;
function state(r: Row) {
  if (r.live) return r.stale ? "来源已更新" : "生效中";
  if (r.status === "rejected") return "已退回";
  if (["accepted", "promoted"].includes(r.status)) return "历史版本";
  return r.report ? "待审核" : "待验证";
}
function splitDescription(r: Row) {
  const [summary, ...reason] = String(r.abstract || "").split("提案理由：");
  return [summary.trim(), reason.join("提案理由：").trim()];
}
function SkillFile({ item }: { item: Row }) {
  const [name, N] = useState(
    "skill-" + item.id.toLowerCase().replace(/[^a-z0-9]+/g, "-"),
  );
  const [desc, D] = useState(splitDescription(item)[0]);
  const description = desc.trim();
  const error =
    !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(name) || name.length > 64
      ? "名称限 1–64 位小写英文字母、数字及单个连接符，首尾不能用连接符。"
      : !description || Array.from(description).length > 1024
        ? "请用 1–1024 个字符说明技能用途与触发场景。"
        : !item.body?.trim()
          ? "缺少技能正文"
          : "";
  const file = [
    "---",
    "name: " + JSON.stringify(name),
    "description: " + JSON.stringify(description),
    "---",
    "",
    item.body,
    "",
  ].join("\n");
  function save() {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([file], { type: "text/markdown;charset=utf-8" }),
    );
    a.download = "SKILL.md";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  return (
    <div className="skillFile">
      <p>
        导出时将文件放在与 name
        同名的目录中。这里的修改仅用于本次导出，不改变平台版本。
      </p>
      <label>
        name
        <input
          value={name}
          onChange={(e) => N(e.target.value)}
          spellCheck={false}
        />
      </label>
      <label>
        description
        <textarea rows={3} value={desc} onChange={(e) => D(e.target.value)} />
      </label>
      {error ? (
        <p role="alert">{error}</p>
      ) : (
        <small>必填字段格式通过 · {name}/SKILL.md</small>
      )}
      {!item.live && <p>此版本未在项目中生效，导出文件仅供审阅。</p>}
      <button className="primary" disabled={!!error} onClick={save}>
        <Download />
        下载 SKILL.md
      </button>
      <pre>{file}</pre>
    </div>
  );
}

function readable(body: string) {
  // Upgrade legacy labels for display only. Never modify the frozen skill.
  let fence = "";
  return body
    .split("\n")
    .map((line) => {
      const marker = line.match(/^\s*(```|~~~)/)?.[1];
      if (marker) {
        if (!fence) fence = marker;
        else if (marker === fence) fence = "";
        return line;
      }
      if (!fence && !line.includes("`")) {
        line = line.replace(
          /(^|[^A-Za-z0-9_])(_[a-zA-Z]\w*_[a-zA-Z*]\w*)/g,
          "$1`$2`",
        );
      }
      return fence
        ? line
        : line.replace(
            /^(适用条件|适用场景|步骤|执行步骤|失败反例|验证动作|注意事项|验证方法|使用边界)[：:]\s*/,
            "\n## $1\n\n",
          );
    })
    .join("\n");
}
const result = (b?: boolean) =>
  b === true ? "通过" : b === false ? "未通过" : "—";
function Checks({ item: r }: { item: Row }) {
  const report = r.report;
  return (
    <>
      {report?.after != null ? (
        <h3>
          通过用例　{report.before} → {report.after} / {r.cases.length}
        </h3>
      ) : (
        <p>
          尚无配对验证结果。下面列出的是计划用例，正文中的历史测试不计入本轮成绩。
        </p>
      )}
      <table>
        <thead>
          <tr>
            <th>验证用例</th>
            <th>基线</th>
            <th>此版本</th>
          </tr>
        </thead>
        <tbody>
          {r.cases.map((c: string) => {
            const pair = report?.cases?.find((v: Row) => v.case === c);
            return (
              <tr key={c}>
                <td>{c}</td>
                <td>{result(pair?.baseline)}</td>
                <td className={pair?.candidate === false ? "miss" : ""}>
                  {result(pair?.candidate)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {!!r.usage?.length && (
        <>
          <h3>后续任务使用记录</h3>
          {r.usage.map((u: Row) => (
            <p key={u.task_id}>
              {u.title} · {u.count} 项检查，{u.failed} 项失败
            </p>
          ))}
        </>
      )}
      {report && (
        <details>
          <summary>原始验证报告</summary>
          <pre>{JSON.stringify(report, null, 2)}</pre>
        </details>
      )}
    </>
  );
}

export function SkillLibrary({
  controls,
  initialId,
  skills,
  candidates,
  pages,
  open,
}: {
  controls?: Parameters<typeof SkillReview>[0]["controls"];
  initialId?: string;
  skills: Row[];
  candidates: Row[];
  pages: Row[];
  open: (id: string) => void;
}) {
  const [selected, S] = useState(initialId || ""),
    [tab, T] = useState(0),
    [q, Q] = useState("");
  const rows: Row[] = candidates
    .filter((c) => c.trial)
    .map((c) => ({ ...c, ...c.trial, live: false }));
  for (const skill of skills) {
    const existing = rows.find((r) => r.id === skill.candidate_id);
    if (existing) Object.assign(existing, skill, { live: true });
    else rows.push({ ...skill, id: skill.candidate_id, live: true });
  }
  const visible = rows
    .filter((r) =>
      [r.title, r.abstract, r.body, state(r), r.id]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
    )
    .sort((a, b) => Number(b.live) - Number(a.live));
  const r = visible.find((r) => r.id === selected) || visible[0];
  if (!rows.length)
    return (
      <section>
        <h2>
          <Blocks />
          还没有技能
        </h2>
        <p>
          完成任务并审核 Wiki 后，可让 Skill Proposer
          提炼操作方法。提案和验证结果会在这里显示。
        </p>
      </section>
    );
  const [summary, reason] = r ? splitDescription(r) : ["", ""];
  const refs = Object.keys(r?.sources || {});
  const versions = rows.filter((x) => x.title === r?.title);
  function select(id: string) {
    S(id);
    T(0);
  }
  let policy = "";
  try {
    if (r?.body.trim().startsWith("{"))
      policy = JSON.stringify(JSON.parse(r.body), null, 2);
  } catch {
    /* ordinary Markdown */
  }
  return (
    <div className="skillShelf">
      <section className="skillIndex">
        <h2>
          <Blocks />
          全部版本 <em>{rows.length}</em>
        </h2>
        <label>
          <Search />
          <input
            aria-label="搜索技能"
            placeholder="搜索技能、正文或状态"
            value={q}
            onChange={(e) => {
              Q(e.target.value);
              T(0);
            }}
          />
        </label>
        <small>
          {skills.length} 个生效 ·{" "}
          {rows.filter((x) => ["proposed","reviewing"].includes(x.status) && !x.live).length} 个提案
        </small>
        {visible.map((item) => (
          <button
            key={item.id}
            className={r.id === item.id ? "picked" : ""}
            onClick={() => select(item.id)}
          >
            <span>{item.title}</span>
            <small>
              <b className={item.live ? "live" : ""}>{state(item)}</b>{" "}
              {item.cases.length} 个用例 · {item.id.slice(-6)}
            </small>
          </button>
        ))}
      </section>
      {!r ? (
        <section>未找到匹配的技能。</section>
      ) : (
        <section className="skillDoc" key={r.id}>
          <div className="skillMeta">
            <b className={r.live ? "live" : ""}>{state(r)}</b>{" "}
            {r.created_at?.slice(0, 10)} · {r.id.slice(-6)}
          </div>
          <h2>{r.title}</h2>
          {summary && <p>{summary}</p>}
          {r.marketVersion && <em>市场版本 v{r.marketVersion}</em>}
          {r.submission==="pending" && <p>已提交，等待平台管理员审批。</p>}
          <SkillReview item={r} controls={r.submission ? undefined : controls} />
          <div className="skillTabs">
            {[
              "使用说明",
              "验证用例 " + r.cases.length,
              "Wiki 来源 " + refs.length,
              policy ? "策略 JSON" : "SKILL.md",
            ].map((t, i) => (
              <button
                className={tab === i ? "active" : ""}
                key={t}
                onClick={() => T(i)}
              >
                {t}
              </button>
            ))}
          </div>
          {tab === 0 && (
            <div className="md">
              {policy ? (
                <pre>{policy}</pre>
              ) : (
                <Markdown remarkPlugins={[gfm]}>{readable(r.body)}</Markdown>
              )}
            </div>
          )}
          {tab === 1 && <Checks item={r} />}
          {tab === 2 && (
            <>
              {reason && (
                <>
                  <h3>提案理由</h3>
                  <p>{reason}</p>
                </>
              )}
              <h3>关联的 Wiki 页面</h3>
              {refs.map((id) => {
                const page = pages.find((p) => p.id === id),
                  rev = r.sources[id].revision;
                return (
                  <button
                    key={id}
                    className="row"
                    disabled={!page}
                    onClick={() => open(id)}
                  >
                    <BookOpen />
                    <span>
                      {page?.title || "页面不可用"}
                      <small>
                        提案依据 r{rev}
                        {page && page.revision !== rev
                          ? " · 打开当前版本 r" + page.revision
                          : ""}
                      </small>
                    </span>
                    <ArrowUpRight />
                  </button>
                );
              })}
              <h3>版本记录</h3>
              {versions.map((v) => (
                <button
                  key={v.id}
                  className="row"
                  onClick={() => {
                    Q("");
                    select(v.id);
                  }}
                >
                  {v.id === r.id
                    ? "正在查看"
                    : v.id === r.baseline_id
                      ? "对照版本"
                      : "同名版本"}{" "}
                  · {state(v)} · {v.created_at?.slice(0, 10)} · {v.id.slice(-6)}
                </button>
              ))}
              <small>正文摘要值　{r.digest}</small>
            </>
          )}
          {tab === 3 && (policy ? <pre>{r.body}</pre> : <SkillFile item={r} />)}

</section>
      )}
    </div>
  );
}
