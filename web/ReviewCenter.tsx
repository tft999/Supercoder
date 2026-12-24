import { createPortal } from "react-dom";
import { CapabilityDetail } from "./TeamSkills";
import { useEffect, useState } from "react";
import { ArrowUpRight, RefreshCw, Search, ShieldCheck } from "lucide-react";
import { api, type Row } from "./deskApi";
import { roleName } from "./SpaceControls";
import { MarketAdmin } from "./MarketAdmin";
import "./reviewCenter.css";

export const manages = (state: Row) =>
  state.review_center &&
  (state.market_admin ||
    state.spaces.some((s: Row) => s.kind === "shared" && s.role === "lead"));

type Entry = {
  team: Row;
  kind: string;
  title: string;
  note: string;
  link?: string;
  request?: Row;
  count?: number;
  capability?: Row;
  actionLabel?: string;
};

export function ReviewCenter({
  state,
  tab,
  save,
  refresh,
  memory,
}: {
  memory: Map<string, Row>;
  state: Row;
  tab: string;
  save: (path: string, data: Row) => void;
  refresh: () => void;
}) {
  const [review, openReview] = useState<{ detail: Row; team: Row }>();
  const [checking, wait] = useState(false);
  const [reviewError, reviewFailed] = useState("");
  async function inspect(entry: Entry) {
    wait(true);
    reviewFailed("");
    try {
      const item = entry.capability!;
      const detail = await api(
        "/skills?team=" + entry.team.id + "&sid=" + item.id,
      );
      if (detail.state !== "pending" || detail.revision !== item.revision) {
        reviewFailed("送审版本已变化，请刷新审核中心后重试。");
        return;
      }
      openReview({ team: entry.team, detail });
    } catch (e: any) {
      reviewFailed(e.message);
    } finally {
      wait(false);
    }
  }
  const key = "reviews/" + state.user + "/" + (tab || "");
  const previous = memory.get(key);
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [query, search] = useState<string>(previous?.query || ""),
    [scope, filter] = useState<string>(previous?.scope || "");
  useEffect(() => {
    memory.set(key, { query, scope });
  }, [key, memory, query, scope]);
  const teams: Row[] = state.spaces.filter(
    (s: Row) => s.kind === "shared" && s.role === "lead",
  );
  useEffect(() => {
    if (
      scope &&
      !state.spaces.some((s: Row) => s.id === scope && s.role === "lead")
    )
      filter("");
  }, [state, scope]);
  const admin = state.market_admin;
  const market = admin && tab === "market";
  useEffect(() => {
    if (market) return;
    let live = true;
    api("/review-center")
      .then((r) => {
        if (live) set(r);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [market]);
  const queue: Entry[] = [],
    grants: Entry[] = [],
    books: Entry[] = [],
    events: Entry[] = [];
  const byBook = new Map<string, Row>();
  const byTeam = new Map<string, Row>();
  for (const team of teams) {
    byTeam.set(team.id, team);
    const root = "#space/" + team.id + "/";
    for (const request of team.pending) {
      if (request.kind === "apply")
        queue.push({
          team,
          kind: "加入申请",
          title: request.username,
          note: "申请成为" + roleName(request.role),
          request,
        });
    }
    if (team.reviews)
      queue.push({
        team,
        kind: "引用申请",
        title: "知识库引用与授权",
        note: "核对来源库、接收空间与申请权限",
        count: team.reviews,
        link: root + "market",
      });
    for (const task of team.quality_work || []) {
      if (task.action === "review")
        queue.push({
          team,
          kind: "治理复核",
          title: task.name + " · v" + task.version,
          note: "核对治理任务的处理结果，不改变发布状态",
          link: root + "quality/" + task.id,
          actionLabel: "复核结果",
        });
    }
    if (team.pending_capabilities) {
      for (const item of team.pending_capabilities)
        queue.push({
          team,
          kind: "能力审核",
          title: item.name,
          note:
            "待审修订 r" +
            item.revision +
            (item.resource_kind === "skill"
              ? " · 查看质量报告与版本变更"
              : " · 核对版本变更"),
          capability: item,
        });
    } else if (team.skill_reviews)
      queue.push({
        team,
        kind: "能力审核",
        title: "团队能力版本",
        note: "检查送审内容与版本变更",
        count: team.skill_reviews,
        link: root + "skills",
      });
    for (const b of state.books.filter(
      (b: Row) => b.team === team.id && b.role === "lead",
    )) {
      byBook.set(b.id, b);
      const path = "#lib/" + b.id + "/";
      const count = data?.drafts[b.id] || 0;
      if (count)
        queue.push({
          team,
          kind: "Wiki 草稿",
          title: b.name,
          note: "核对来源后发布",
          link: path + "wiki",
          count,
        });
      books.push({
        team,
        kind: b.options.category === "faq" ? "问答库" : "文档库",
        title: b.name,
        note:
          b.docs +
          " 份原文 · " +
          b.pages +
          " 篇 Wiki" +
          (count ? " · " + count + " 篇待审" : ""),
        link: path + (state.operations ? "health" : "settings"),
      });
    }
  }
  for (const g of data?.grants || []) {
    const book = byBook.get(g.library);
    if (book)
      grants.push({
        team: byTeam.get(book.team)!,
        kind: roleName(g.permission),
        title: book.name + " → " + g.recipient,
        note: g.actor ? g.actor + " · " + g.updated.slice(0, 16) : "历史授权",
        link: "#lib/" + book.id + "/settings",
      });
  }
  for (const e of data?.activity || []) {
    const book = byBook.get(e.target);
    const team = byTeam.get(book?.team || e.target);
    if (team)
      events.push({
        team,
        kind: e.action,
        title: (book ? book.name + " → " : "") + e.detail,
        note: e.actor + " · " + e.created.slice(0, 16),
      });
  }
  const tabs: [string, string, Entry[]][] = [
    ["", "待审核", queue],
    ["grants", "共享授权", grants],
    ["books", "知识维护", books],
    ["activity", "空间记录", events],
  ];
  if (admin) tabs.push(["market", "市场审核", []]);
  const current = tabs.find((t) => t[0] === (tab || "")) || tabs[0];
  const visible = current[2].filter(
    (r) =>
      (!scope || scope === r.team.id) &&
      [r.title, r.kind, r.team.name, r.note]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const total = queue.reduce((sum, r) => sum + (r.count || 1), 0);
  function decide(row: Entry, accept: boolean) {
    const r = row.request!;
    if (
      confirm(
        (accept ? "批准" : "拒绝") +
          r.username +
          " 以" +
          roleName(r.role) +
          "身份加入「" +
          row.team.name +
          "」？",
      )
    )
      save("/requests/" + r.id, { accept });
  }
  return (
    <section className="rc">
      <header className="line">
        <div>
          <h1>审核中心</h1>
          <small>
            管理 {teams.length} 个共享空间{admin ? " · 企业管理员" : ""}
          </small>
        </div>
        <div className="rc-actions">
          {admin && state.operations && (
            <a href="#admin">
              企业管理 <ArrowUpRight />
            </a>
          )}
          <button onClick={refresh}>
            <RefreshCw />
            刷新
          </button>
        </div>
      </header>
      {reviewError && <p role="alert">{reviewError}</p>}
      {review &&
        createPortal(
          <CapabilityDetail
            space={review.team}
            detail={review.detail}
            close={() => openReview(undefined)}
            refresh={refresh}
          />,
          document.body,
        )}
      <nav>
        {tabs.map(([id, label]) => (
          <a
            key={id}
            aria-current={current[0] === id ? "page" : undefined}
            href={"#reviews" + (id ? "/" + id : "")}
          >
            {label}
            {id === "" && data && <b>{total}</b>}
            {id === "market" && <b>{state.market_pending}</b>}
          </a>
        ))}
      </nav>
      <div className="rc-filters">
        <label>
          <Search />
          <input
            type="search"
            aria-label="搜索审核中心"
            placeholder={
              market ? "搜索资源、申请人或空间" : "搜索名称、空间或操作"
            }
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        {!market && (
          <select
            aria-label="筛选管理空间"
            value={scope}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">全部管理空间</option>
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        )}
      </div>
      {market ? (
        <div className="rm">
          <MarketAdmin user={state.user} query={query} refresh={refresh} />
        </div>
      ) : error ? (
        <p role="alert">{error}</p>
      ) : !data ? (
        <p>正在读取审核事项…</p>
      ) : (
        <>
          <div className="line">
            <small>
              {current[0] === "activity"
                ? "最近 100 条成员与共享变更"
                : current[0] === "grants"
                  ? "本空间知识库对外授予的访问权限"
                  : current[0] === "books"
                    ? "查看知识健康、反馈与维护建议"
                    : "治理复核只确认任务结果，发布版本需单独审核。"}
            </small>
            <small>显示 {visible.length} 条</small>
          </div>
          <div className="rc-list">
            {!visible.length && (
              <div className="rc-empty">
                <ShieldCheck />
                {query || scope
                  ? "没有匹配的记录"
                  : "暂无" + current[1] + (current[0] === "" ? "事项" : "")}
              </div>
            )}
            {visible.map((r, i) => (
              <article key={i}>
                <span>{r.kind}</span>
                <div>
                  <strong>{r.title}</strong>
                  <small>{r.note}</small>
                </div>
                <a href={"#space/" + r.team.id + "/overview"}>{r.team.name}</a>
                <div className="rc-actions">
                  {r.request ? (
                    <>
                      <button onClick={() => decide(r, false)}>拒绝</button>
                      <button className="solid" onClick={() => decide(r, true)}>
                        批准加入
                      </button>
                    </>
                  ) : r.capability ? (
                    <button disabled={checking} onClick={() => inspect(r)}>
                      审核版本
                      <ArrowUpRight />
                    </button>
                  ) : r.link ? (
                    <a href={r.link}>
                      {r.actionLabel ||
                        (r.count
                          ? "处理 " + r.count + " 项"
                          : current[0] === "grants"
                            ? "管理授权"
                            : "查看维护")}
                      <ArrowUpRight />
                    </a>
                  ) : null}
                </div>
              </article>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
