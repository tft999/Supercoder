import { useEffect, useState } from "react";
import { Database, BookOpen, RefreshCw } from "lucide-react";
import { api, type Row } from "./deskApi";
import "./knowledge.css";

const names: Row = {
  done: "已完成",
  running: "处理中",
  pending: "排队中",
  failed: "失败",
};
export function KnowledgeActivity({
  book,
  tab,
  reload,
}: {
  book: Row;
  tab: string;
  reload: () => void;
}) {
  const [revision, update] = useState(0);
  const [data, D] = useState<Row>(),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const root = "/" + book.id;
  const lead = book.role === "lead";
  const editor = lead || (book.role === "member" && book.options.members_wiki);
  const auto = book.options.automation;
  useEffect(() => {
    let live = true,
      timer: number;
    async function refresh() {
      try {
        const d = await api(root + "/activity");
        if (live) {
          D(d);
          timer = window.setTimeout(
            refresh,
            d.jobs.some((j: Row) => ["running", "pending"].includes(j.state))
              ? 1800
              : 12000,
          );
        }
      } catch (e: any) {
        if (live) E(e.message);
      }
    }
    refresh();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [root, revision]);
  const job = (kind: string) => data?.jobs.find((j: Row) => j.kind === kind);
  async function act(path: string, body: Row = {}) {
    B(true);
    E("");
    try {
      await api(root + path, body);
      if (path.startsWith("/drafts") && body.accept) {
        reload();
        return;
      }
      update((n) => n + 1);
    } catch (e: any) {
      E(e.message);
    } finally {
      B(false);
    }
  }
  const status = (kind: string, can: boolean) => {
    const j = job(kind);
    return (
      <div className="job">
        <div className="inline wrap">
          {kind === "index" ? <Database /> : <BookOpen />}
          <b>{kind === "index" ? "检索索引" : "Wiki Maintainer"}</b>
          <span className={"state " + (j?.state || "")}>
            {j ? names[j.state] : "等待资料"}
          </span>
          {can && book.docs > 0 && (
            <button
              disabled={busy || ["pending", "running"].includes(j?.state)}
              onClick={() => act("/rebuild/" + kind)}
            >
              <RefreshCw />
              {j?.state === "failed"
                ? "重试"
                : kind === "index"
                  ? "检查索引"
                  : "重新整理"}
            </button>
          )}
        </div>
        <small>
          {kind === "index"
            ? dSummary
            : auto === "auto"
              ? "自动发布 · 冲突和人工修订需审核"
              : "先审后发 · 资料变化时自动起草"}
        </small>
        {j?.updated && <small>最近处理 · {j.updated}</small>}
        {j?.error && (
          <div className="issue">
            {j.error} · 第 {j.attempt} 次
            {j.state === "pending" ? "，将自动重试" : ""}
          </div>
        )}
      </div>
    );
  };
  const dSummary = data
    ? data.passages +
      " 个片段 · " +
      data.vectors +
      " 个语义向量" +
      (book.options.rerank ? " · BGE 重排" : "")
    : "正在读取";
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <details className="rd-activity">
        <summary>
          索引与维护　
          {data?.jobs.some((j: Row) => j.state === "failed") ? (
            <span className="state failed">处理失败</span>
          ) : data?.jobs.some((j: Row) =>
              ["running", "pending"].includes(j.state),
            ) ? (
            <span className="state">处理中</span>
          ) : null}
        </summary>
        <div className="activity">
          {status("index", lead)}
          {book.options.wiki &&
            (auto !== "off" ? (
              status("wiki", editor)
            ) : (
              <div className="job">
                <b>Wiki · 按需维护</b>
                <small>
                  {lead ? (
                    <a href={"#lib" + root + "/settings"}>
                      在维护设置中开启自动整理 →
                    </a>
                  ) : (
                    "由维护者选择资料整理主题"
                  )}
                </small>
              </div>
            ))}
        </div>
      </details>
      {data && data.pages !== book.pages && (
        <button onClick={reload}>Wiki 已更新，刷新主题列表</button>
      )}
      {!!data?.drafts.length &&
        (tab !== "wiki" ? (
          <a className="reviewLink" href={"#lib" + root + "/wiki"}>
            {data.drafts.length} 个主题待审核 →
          </a>
        ) : (
          <>
            <h2>待审核 · {data.drafts.length}</h2>
            {data.drafts.map((d: Row) => (
              <details className="proposal" key={d.id}>
                <summary>
                  {d.page.version ? "修订" : "新增"} · {d.page.title}　
                  <small>
                    {d.evidence.length} 份来源{" "}
                    {d.reasons.length ? " · 需核对" : ""}
                  </small>
                </summary>
                {d.reasons.map((r: string, i: number) => (
                  <p className="issue" key={i}>
                    {r}
                  </p>
                ))}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    act("/drafts/" + d.id, {
                      accept: true,
                      body: new FormData(e.currentTarget).get("body"),
                    });
                  }}
                >
                  <div className="compare">
                    {d.previous && (
                      <div>
                        <b>当前版本 v{d.page.version}</b>
                        <pre>{d.previous}</pre>
                      </div>
                    )}
                    <label>
                      待发布正文
                      <textarea
                        name="body"
                        required
                        defaultValue={d.page.body}
                      />
                    </label>
                  </div>
                  {d.evidence.map((r: Row, i: number) => (
                    <blockquote key={r.id}>
                      <a
                        target="_blank"
                        rel="opener"
                        href={"#lib" + root + "/doc/" + r.id}
                      >
                        [{i + 1}] {r.title} · v{r.version}
                      </a>
                      <div>{r.quote}</div>
                    </blockquote>
                  ))}
                  <div className="inline">
                    <button disabled={busy} className="solid">
                      审核发布
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => act("/drafts/" + d.id, { accept: false })}
                    >
                      舍弃草稿
                    </button>
                  </div>
                </form>
              </details>
            ))}
          </>
        ))}
    </>
  );
}
