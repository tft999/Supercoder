import { useState, useEffect } from "react";
import { MessageSquarePlus, ArrowUpRight, Check } from "lucide-react";
import { api, type Row } from "./deskApi";
import { KnowledgeActivity } from "./KnowledgeActivity";
import "./operations.css";

export function useRemote(path: string) {
  const [data, set] = useState<any>(),
    [error, fail] = useState(""),
    [stamp, reload] = useState(0),
    [busy, wait] = useState(false);
  useEffect(() => {
    let active = true;
    api(path)
      .then((x) => {
        if (active) set(x);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [path, stamp]);
  async function act(url: string, body: Row) {
    if (busy) return false;
    fail("");
    wait(true);
    try {
      await api(url, body);
      reload((n) => n + 1);
      return true;
    } catch (e: any) {
      fail(e.message);
      return false;
    } finally {
      wait(false);
    }
  }
  return { data, error, busy, act, refresh: () => reload((n) => n + 1) };
}
export function Feedback({
  kind,
  id,
  version = 0,
}: {
  kind: string;
  id: string;
  version?: number;
}) {
  const [pending, set] = useState(false),
    [mode, show] = useState(""),
    [error, fail] = useState(""),
    [note, type] = useState("");
  async function submit(category: string) {
    set(true);
    fail("");
    try {
      await api("/quality", {
        kind,
        resource: id,
        version,
        category,
        note: category === "helpful" || category === "used" ? "" : note,
      });
      show("sent");
      type("");
    } catch (e: any) {
      fail(e.message);
    } finally {
      set(false);
    }
  }
  if (mode === "sent")
    return (
      <small className="op-feedback">
        <Check />
        已提交 · <a href="#feedback">查看反馈</a>
        <button onClick={() => show("")}>继续反馈</button>
      </small>
    );
  return (
    <div className="op-feedback">
      {!mode ? (
        <>
          <button disabled={pending} onClick={() => show("issue")}>
            <MessageSquarePlus />
            {kind === "library" ? "报告知识缺口" : "反馈"}
          </button>
          {kind !== "library" && (
            <button disabled={pending} onClick={() => submit("helpful")}>
              有帮助
            </button>
          )}
        </>
      ) : (
        <>
          <input
            aria-label="问题说明"
            maxLength={600}
            placeholder="说明缺失或错误，勿粘贴敏感信息"
            value={note}
            onChange={(e) => type(e.target.value)}
          />
          <button onClick={() => show("")}>取消</button>
          <button
            className="solid"
            disabled={pending || !note.trim()}
            onClick={() => submit(kind === "library" ? "missing" : "error")}
          >
            发给维护人
          </button>
        </>
      )}
      {error && <small role="alert">{error}</small>}
    </div>
  );
}
const labels: Row = {
  open: "待处理",
  working: "处理中",
  verify: "待复核",
  closed: "已关闭",
  take: "接手",
  resolve: "提交处理结果",
  confirm: "确认解决",
  reopen: "仍有问题",
  missing: "知识缺口",
  error: "内容问题",
  suggest: "建议",
};
function Ticket({ r, act, busy }: { r: Row; act: any; busy: boolean }) {
  const [note, write] = useState("");
  const actions =
    r.state === "verify"
      ? r.mine
        ? ["confirm", "reopen"]
        : []
      : r.manage && r.state !== "closed"
        ? r.state === "open"
          ? ["take", "resolve"]
          : ["resolve"]
        : [];
  const target =
    r.kind === "skill"
      ? r.manage
        ? "#space/" + r.team + "/skills/improve-" + r.resource
        : "#skills"
      : "#lib/" +
        r.library +
        "/" +
        (r.kind === "library" ? "doc" : r.kind + "/" + r.resource);
  return (
    <article className="op-card">
      <div className="line">
        <a href={target}>
          {r.title} {r.version ? "· v" + r.version : ""} <ArrowUpRight />
        </a>
        <span className={"op-pill " + r.state}>{labels[r.state]}</span>
      </div>
      <small>
        {r.owner} · {labels[r.category]}{r.turn_ref && " · DSH 回复 " + r.turn_ref.slice(0,8)} · {r.reporter} · {r.updated}
        {r.current > r.version ? " · 现为 v" + r.current : ""}
      </small>
      <p>{r.note}</p>
      {r.history.map((h: Row, i: number) => (
        <div key={i} className="op-trace">
          <small>
            {h.actor} · {labels[h.action]} · {h.created}
          </small>
          {h.note && <p>{h.note}</p>}
        </div>
      ))}
      {actions.length > 0 && (
        <div className="op-row">
          <input
            aria-label="处理说明"
            value={note}
            maxLength={600}
            placeholder={
              r.state === "verify"
                ? "如仍未解决，请说明原因"
                : "说明修订版本或处理结果"
            }
            onChange={(e) => write(e.target.value)}
          />
          {actions.map((action) => (
            <button
              key={action}
              className={
                ["resolve", "confirm"].includes(action) ? "solid" : "outline"
              }
              disabled={
                busy || (["resolve", "reopen"].includes(action) && !note.trim())
              }
              onClick={async () => {
                if (
                  await act("/quality/ticket/" + r.id, {
                    action,
                    revision: r.revision,
                    note,
                  })
                )
                  write("");
              }}
            >
              {labels[action]}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}
export function Inbox({
  reload,
  library,
  name,
}: {
  reload: () => void;
  library?: string;
  name?: string;
}) {
  const { data: all, error, busy, act } = useRemote("/quality");
  const [tab, select] = useState(library ? "团队记录" : "待我处理");
  if (!all) return <p>{error || "正在加载…"}</p>;
  const data = library ? all.filter((r: Row) => r.library === library) : all;
  const sets: Record<string, Row[]> = {
    待我处理: data.filter(
      (r: Row) =>
        (r.mine && r.state === "verify") ||
        (r.manage && ["open", "working"].includes(r.state)),
    ),
    我提交的: data.filter((r: Row) => r.mine),
    团队记录: data.filter((r: Row) => r.manage),
  };
  return (
    <div className="ops">
      <h1>反馈与待办</h1>
      {library && (
        <div className="line">
          <a href={"#lib/" + library + "/health"}>
            {name || "当前知识库"} · 知识健康
          </a>
          <a href="#feedback">查看全部反馈</a>
        </div>
      )}
      <div className="sg-tabs">
        {Object.entries(sets).map(([k, v]) => (
          <button key={k} aria-pressed={k === tab} onClick={() => select(k)}>
            {k} {v.length}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {sets[tab].map((r) => (
        <Ticket
          key={r.id}
          r={r}
          busy={busy}
          act={async (url: string, b: Row) => {
            const ok = await act(url, b);
            if (ok) reload();
            return ok;
          }}
        />
      ))}
      {!sets[tab].length && (
        <div className="op-card">
          这里暂时没有反馈。可从文档、能力详情或本地助手回复提交问题。
        </div>
      )}
    </div>
  );
}
export function Health({ book, reload }: { book: Row; reload: () => void }) {
  const path = "/" + book.id;
  const { data, error, act, busy } = useRemote("/quality/health" + path);
  const { data: activity, error: jobError } = useRemote(path + "/activity");
  if (!data || !activity) return <p>{error || jobError || "正在核对来源…"}</p>;
  const open = data.feedback
    .filter((r: Row) => r.state !== "closed")
    .reduce((n: number, r: Row) => n + r.total, 0);
  const useful =
    data.feedback.find((r: Row) => r.category === "helpful")?.total || 0;
  return (
    <div className="ops">
      <div className="op-stats">
        {[
          ["待审主题", activity.drafts.length],
          [
            "需核对草稿",
            activity.drafts.filter((d: Row) => d.reasons.length).length,
          ],
          ["来源异常", data.stale.length],
          ["90 天未复核", data.old.length],
          [
            "失败任务",
            activity.jobs.filter((j: Row) => j.state === "failed").length,
          ],
        ].map(([title, count]) => (
          <div key={title}>
            <small>{title}</small>
            <strong>{count}</strong>
          </div>
        ))}
      </div>
      <div className="op-card line">
        <span>
          未关闭反馈 {open}　·　有帮助 {useful}
        </span>
        <a href={"#feedback/" + book.id}>处理反馈 →</a>
      </div>
      {error && <p role="alert">{error}</p>}
      {data.stale.map((r: Row) => (
        <div key={r.id} className="op-card line">
          <div>
            <b>{r.title}</b>
            <p>{r.reason}</p>
          </div>
          <a href={"#lib" + path + "/edit/" + r.id}>核对并修订 →</a>
        </div>
      ))}
      {data.old.map((r: Row) => (
        <div key={r.id} className="op-card line">
          <div>
            <a href={"#lib" + path + "/doc/" + r.id}>{r.title}</a>
            <p>最后更新 {r.updated}</p>
          </div>
          <button
            disabled={busy}
            onClick={() => act("/quality/check/" + r.id + "/" + r.version, {})}
          >
            已复核，内容有效
          </button>
        </div>
      ))}
      <KnowledgeActivity book={book} tab="wiki" reload={reload} />
    </div>
  );
}
