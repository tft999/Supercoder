import { useSheet } from "./DeskFeedback";
import { ResourceProfile } from "./ResourceProfile";
import { Builtins } from "./Assistants";
import { useDiscovery, modeLabel } from "./Discovery";
import { MarketAdmin } from "./MarketAdmin";
import { types } from "./Capabilities";
import { CapabilityDetail, TeamSkills } from "./TeamSkills";
import { useState, useEffect, type ReactNode } from "react";
import { api, type Row } from "./deskApi";
import {
  LibraryBig,
  Star,
  Search,
  X,
  ArrowRight,
  ArrowUpRight,
  Store,
  LockKeyhole,
  Clock3,
  Send,
  BookOpen,
} from "lucide-react";
import "./resourceMarket.css";

type Save = (path: string, data: Row, next?: (result: Row) => string) => void;
const active = (r: Row) => ["pending", "suggested"].includes(r.state);
const status = (r: Row) =>
  (
    ({
      suggested: "待本团队确认",
      pending: "待资源方审批",
      withdrawn: "已撤回",
      rejected: "未通过",
      approved: r.granted ? "已授权" : "授权已撤销",
      closed: "已关闭",
    }) as Row
  )[r.state];
const root = "/catalog";
const path = (b: Row, tab = "doc") => "#lib/" + b.id + "/" + tab;
function useLoad(url: string) {
  const [result, set] = useState<Row>(),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    api(url)
      .then((d) => {
        if (live) set(d);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [url]);
  return { result, error };
}
function Sheet({
  title,
  children,
  close,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
}) {
  const el = useSheet();
  return (
    <dialog ref={el} className="rm-sheet" aria-label={title} onCancel={close}>
      <div className="line">
        <h3>{title}</h3>
        <button onClick={close} aria-label="关闭">
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}
function Intro({ entry }: { entry: Row }) {
  return (
    <div className="rm-intro">
      <small>{entry.owner} · 知识库</small>
      <h3>{entry.title || "资源名称"}</h3>
      <p>{entry.description || "适用场景与使用说明"}</p>
      <div className="rm-tags">
        {entry.tags
          .split(/[，,\s]+/)
          .filter(Boolean)
          .map((t: string, i: number) => (
            <span key={i}>{t}</span>
          ))}
      </div>
      {entry.example && <blockquote>示例问题　{entry.example}</blockquote>}
    </div>
  );
}
export function Publish({ book, save }: { book: Row; save: Save }) {
  const { result, error } = useLoad(root + "/manage/" + book.id);
  const [draft, edit] = useState<Row>();
  if (error) return <p role="alert">{error}</p>;
  if (!result) return null;
  const live = !!result.live,
    review = result.review,
    pending = review?.state === "pending";
  const previous = ["rejected", "withdrawn"].includes(review?.state)
    ? review.payload.candidate
    : result;
  return (
    <section className="panel rm-publish">
      <div className="line">
        <h3>
          <Store />
          资源市场
        </h3>
        <small>{live ? "已上架 · " + result.title : "未上架"}</small>
      </div>
      <p>
        市场管理员审核通过后，员工可查看对外介绍。其他空间仍需单独申请整库访问权限。
      </p>
      {pending && (
        <div className="rm-callout">
          待市场审核 · {review.title}
          {live ? "，现有介绍继续展示" : ""}
          <button
            onClick={() =>
              save("/market/review/" + review.id, { action: "withdraw" })
            }
          >
            撤回申请
          </button>
        </div>
      )}
      {review?.state === "rejected" && (
        <p className="rm-callout">市场已退回 · {review.comment}</p>
      )}
      {review?.state === "removed" && review.comment && (
        <p>下架原因 · {review.comment}</p>
      )}
      <div className="rm-actions">
        <button
          className="outline"
          disabled={pending}
          onClick={() =>
            edit({
              title: previous?.title || "",
              description: previous?.description || "",
              tags: previous?.tags || "",
              example: previous?.example || "",
              revision: result.revision || 0,
            })
          }
        >
          {live ? "编辑市场介绍" : "申请上架"}
        </button>
        {live && (
          <>
            <a href={"#space/" + book.team + "/market"}>查看申请</a>
            <button
              onClick={() => {
                if (
                  confirm(
                    "下架将关闭未完成的申请，保留已授权空间的访问权限。继续？",
                  )
                )
                  save(
                    root + "/unpublish/" + book.id + "/" + result.revision,
                    {},
                  );
              }}
            >
              下架
            </button>
          </>
        )}
      </div>
      {draft && (
        <Sheet
          title={live ? "编辑市场介绍" : "上架知识库"}
          close={() => edit(undefined)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (
                live &&
                !confirm(
                  "审核通过后新介绍将替换旧介绍，未完成的引用申请需重新提交。确定送审？",
                )
              )
                return;
              save(root + "/publish/" + book.id, draft);
            }}
          >
            <small>
              仅填写可以向全体员工公开的信息。请勿粘贴内部原文或敏感信息。
            </small>
            {["title", "description", "tags", "example"].map((key, i) => (
              <label key={key}>
                {["对外名称", "适用场景", "标签 · 空格分隔", "示例问题"][i]}
                {key === "description" ? (
                  <textarea
                    required
                    maxLength={500}
                    value={draft[key]}
                    onChange={(e) => edit({ ...draft, [key]: e.target.value })}
                  />
                ) : (
                  <input
                    required={i === 0}
                    value={draft[key]}
                    maxLength={i === 3 ? 180 : 80}
                    onChange={(e) => edit({ ...draft, [key]: e.target.value })}
                  />
                )}
              </label>
            ))}
            <b>员工看到的介绍</b>
            <Intro entry={{ ...draft, owner: book.owner }} />
            <button
              disabled={!draft.title.trim() || !draft.description.trim()}
              className="solid"
            >
              提交市场审核
            </button>
          </form>
        </Sheet>
      )}
    </section>
  );
}
function Requests({
  requests,
  state,
  space,
  save,
  open,
  items,
}: {
  requests: Row[];
  state: Row;
  space?: Row;
  save: Save;
  open: (e: Row) => void;
  items: Row[];
}) {
  const [comment, note] = useState<Record<string, string>>({});
  const mine = !space;
  const rows = requests.filter((r) =>
    space
      ? space.id === r.target || (space.id === r.team && r.sponsor)
      : r.applicant === state.user,
  );
  const can = (r: Row) =>
    space &&
    ((r.state === "suggested" && r.target === space.id) ||
      (r.state === "pending" && r.team === space.id));
  return (
    <div className="rm-requests">
      {!rows.length && (
        <p className="rm-empty">
          {mine
            ? "还没有申请，浏览资源后可以为所在团队申请引用。"
            : "暂无申请记录"}
        </p>
      )}
      {rows
        .sort((a, b) => Number(can(b) || false) - Number(can(a) || false))
        .map((r) => {
          const listing = items.find((i) => i.id === r.listing),
            suggest = r.state === "suggested";
          const decide = (action: string) =>
            save(root + "/decide/" + r.id, {
              action,
              comment: comment[r.id] || "",
            });
          return (
            <div className="panel" key={r.id}>
              <div className="line">
                <h3>{r.title}</h3>
                <span
                  className={
                    "rm-state " + (active(r) ? "wait" : r.granted ? "ok" : "")
                  }
                >
                  {status(r)}
                </span>
              </div>
              <small>
                {r.owner} → {r.destination}　·　{r.applicant} 发起　·　
                {r.created.slice(0, 16)}
              </small>
              <p>{r.reason}</p>
              {r.comment && <p>处理说明　{r.comment}</p>}
              {can(r) && (
                <>
                  <div className="rm-callout">
                    {suggest
                      ? "确认后将代表「" +
                        r.destination +
                        "」向「" +
                        r.owner +
                        "」申请整库只读权限。"
                      : "批准后「" +
                        r.destination +
                        "」所有成员可阅读整库文档、Wiki、历史版本及未来更新。"}
                  </div>
                  <input
                    maxLength={200}
                    placeholder={
                      suggest ? "拒绝原因（选填）" : "处理说明（选填）"
                    }
                    value={comment[r.id] || ""}
                    onChange={(e) =>
                      note({ ...comment, [r.id]: e.target.value })
                    }
                  />
                </>
              )}
              <div className="rm-actions">
                {can(r) && (
                  <>
                    <button
                      className="solid"
                      onClick={() => decide(suggest ? "submit" : "approve")}
                    >
                      {suggest ? "确认并提交" : "批准只读引用"}
                    </button>
                    <button onClick={() => decide("reject")}>拒绝</button>
                  </>
                )}
                {r.applicant === state.user && active(r) && (
                  <button onClick={() => decide("withdraw")}>撤回申请</button>
                )}
                {listing && (
                  <button onClick={() => open(listing)}>
                    资源详情 <ArrowRight />
                  </button>
                )}
                {!!r.granted &&
                  state.spaces.some((s: Row) => s.id === r.target) && (
                    <a href={"#space/" + r.target}>进入引用空间</a>
                  )}
              </div>
            </div>
          );
        })}
    </div>
  );
}
function Detail({
  initialEnvironment,
  entry,
  state,
  data,
  close,
}: {
  entry: Row;
  state: Row;
  data: Row;
  close: (changed?: boolean) => void;
  initialEnvironment?: string;
}) {
  const book = state.books.find((b: Row) => b.id === entry.library);
  const targets = state.spaces.filter(
    (s: Row) =>
      s.kind === "shared" &&
      s.id !== entry.team &&
      s.role !== "viewer" &&
      !book?.via.some((v: Row) => v.team === s.id),
  );
  const [target, set] = useState(targets[0]?.id || ""),
    [reason, why] = useState(""),
    [project, pick] = useState(
      initialEnvironment || state.contexts.find((p: Row) => p.active)?.id,
    ),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [done, finish] = useState("");
  const team = targets.find((s: Row) => s.id === target),
    ctx = state.contexts.find((p: Row) => p.id === project);
  const existing = data.requests.find(
    (r: Row) => r.listing === entry.id && r.target === target && active(r),
  );
  async function send(action: string) {
    wait(true);
    fail("");
    try {
      await api(
        root + "/" + entry.id + "/" + action,
        action === "request"
          ? { target, reason, revision: entry.revision }
          : { project },
      );
      finish(action);
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  return (
    <Sheet
      title="资源详情"
      close={() => {
        if (!busy) close(!!done);
      }}
    >
      <Intro entry={entry} />
      {error && <p role="alert">{error}</p>}
      {done ? (
        <div className="rm-callout">
          <b>
            {done === "request"
              ? team.role === "lead"
                ? "已提交给资源方"
                : "已提交给本团队负责人"
              : "已加入「" + ctx.name + "」"}
          </b>
          <p>
            {done === "request"
              ? "可在我的申请中查看进度。"
              : "网页默认环境未切换。Harness 仍遵循当前会话的检索设置。"}
          </p>
          <a
            href={
              done === "request" ? "#market/mine" : "#environments/" + project
            }
            onClick={() => close(true)}
          >
            {done === "request" ? "查看申请" : "查看工作环境"} →
          </a>
        </div>
      ) : (
        <>
          {book && (
            <section>
              <div className="line">
                <b>已获得访问权限</b>
                <a href={path(book)}>
                  打开知识库 <ArrowUpRight />
                </a>
              </div>
              {book.options.agent ? (
                <>
                  <label>
                    选择工作环境
                    <select
                      value={project}
                      onChange={(e) => pick(e.target.value)}
                    >
                      {state.contexts.map((p: Row) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!ctx.tools.search ? (
                    <a href={"#environments/" + project}>
                      此环境已关闭检索，前往环境设置
                    </a>
                  ) : ctx.libraries.includes(book.id) ? (
                    <small>此环境已包含该库</small>
                  ) : (
                    <button
                      disabled={busy}
                      className="solid"
                      onClick={() => send("attach")}
                    >
                      加入此工作环境
                    </button>
                  )}
                </>
              ) : (
                <small>此库未开放 Agent 检索，仅供网页阅读。</small>
              )}
            </section>
          )}
          {team ? (
            <section>
              <b>为团队申请引用</b>
              <label>
                目标共享空间
                <select value={target} onChange={(e) => set(e.target.value)}>
                  {targets.map((s: Row) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              {existing ? (
                <p>{status(existing)} · 无需重复提交</p>
              ) : (
                <>
                  <textarea
                    maxLength={300}
                    placeholder="说明团队用途，供审批人查看"
                    value={reason}
                    onChange={(e) => why(e.target.value)}
                  />
                  <small>
                    批准后目标空间全员可阅读整库，包括历史版本和后续更新。
                  </small>
                  <button
                    disabled={busy || !reason.trim()}
                    className="solid"
                    onClick={() => send("request")}
                  >
                    <Send />
                    {team.role === "lead" ? "提交申请" : "建议团队引入"}
                  </button>
                </>
              )}
            </section>
          ) : (
            !book && (
              <p>
                请先<a href="#spaces">创建或加入共享空间</a>
                。访客不能代表团队申请。
              </p>
            )
          )}
        </>
      )}
    </Sheet>
  );
}
function MarketProfile({
  item,
  state,
  environment,
  close,
  open,
  onChange,
}: {
  item: Row;
  state: Row;
  environment?: string;
  close: () => void;
  open: (id: string) => void;
  onChange: () => void;
}) {
  const { result, error } = useLoad(
    "/resources/" + encodeURIComponent(item.resource_id),
  );
  return (
    <Sheet title="资源详情" close={close}>
      {error ? (
        <p role="alert">{error}</p>
      ) : !result ? (
        <p role="status">正在核对权限…</p>
      ) : (
        <ResourceProfile
          data={result}
          state={state}
          initialEnvironment={environment}
          open={open}
          onChange={onChange}
        />
      )}
    </Sheet>
  );
}

export function ResourceMarket({
  memory,
  state,
  save,
  space,
  tab = "",
  resourceId,
  refresh,
}: {
  state: Row;
  save: Save;
  space?: Row;
  tab?: string;
  resourceId?: string;
  memory?: Map<string, Row>;
  refresh: () => void;
}) {
  const { result: data, error } = useLoad(root + "?unified=true");
  const cacheKey = state.user + "/market/" + tab;
  const desktop = matchMedia("(min-width: 761px)").matches;
  const previous = desktop ? memory?.get(cacheKey) : undefined;
  const [profile, preview] = useState<Row>();
  const [target, setTarget] = useState<string>();
  const [q, search] = useState<string>(previous?.q || ""),
    [cap, inspect] = useState<Row>(),
    [kind, setKind] = useState<string>(previous?.kind || ""),
    [team, filter] = useState<string>(previous?.team || ""),
    [entry, show] = useState<Row>(),
    [stars, mark] = useState<Record<string, boolean>>({}),
    [issue, report] = useState("");
  const projects: Row[] = state.contexts.filter((x: Row) => x.ipd);
  const [environment, selectEnvironment] = useState<string>(
    projects.some((p) => p.id === previous?.environment)
      ? previous!.environment
      : "",
  );
  const current = state.contexts.find((x: Row) =>
    environment ? x.id === environment : x.active,
  );
  const [personalize, toggle] = useState<boolean>(
    previous?.personalize ?? true,
  );
  const [recommend, choose] = useState<boolean>(
    (previous?.recommend && !!current?.ipd) || false,
  );
  useEffect(() => {
    if (!desktop) return;
    memory?.set(cacheKey, {
      q,
      kind,
      team,
      environment,
      personalize,
      recommend,
    });
  }, [
    desktop,
    memory,
    cacheKey,
    q,
    kind,
    team,
    environment,
    personalize,
    recommend,
  ]);
  const [revision, update] = useState(0);
  const [effective, resolve] = useState<Row>();
  const scope =
    desktop &&
    !space &&
    state.environment_choices &&
    ["", "skills", "stars"].includes(tab)
      ? current?.id
      : undefined;
  useEffect(() => {
    if (!scope) return;
    let live = true;
    resolve(undefined);
    api("/environments/" + encodeURIComponent(scope) + "/resources")
      .then((result) => {
        if (live) resolve(result);
      })
      .catch(() => {
        if (live) resolve({ error: true });
      });
    return () => {
      live = false;
    };
  }, [scope, revision]);
  const activeScope =
    effective?.environment_id === scope ? effective : undefined;
  const usage = new Map<string, Row>(
    (activeScope?.resources || []).map((x: Row) => [x.resource_id, x]),
  );
  const libraries = new Set(
    (activeScope?.knowledge || []).map((x: Row) => x.resource_id),
  );
  function usageText(i: Row) {
    if (!scope || !activeScope) return "";
    const r = usage.get(i.resource_id);
    if (!r) return "";
    if (r.status === "unavailable") return " · 不可用";
    if (r.origin === "off") return " · 已关闭";
    if (!r.version) return " · 未启用";
    return (
      " · " +
      (r.status === "manual"
        ? "手动连接"
        : r.origin === "environment"
          ? "固定"
          : "使用") +
      " v" +
      r.version
    );
  }
  const unified = (item: Row) =>
    state.resource_directory && item.resource_id && desktop;
  async function openCapability(item: Row) {
    try {
      inspect(
        await api("/skills?market=true&sid=" + encodeURIComponent(item.id)),
      );
    } catch (e: any) {
      report(e.message);
    }
  }
  const enabled = !!(
    state.resource_discovery &&
    !space &&
    tab !== "builtin" &&
    tab !== "admin" &&
    tab !== "mine" &&
    (q.trim() || recommend)
  );
  const found = useDiscovery(enabled, {
    query: q.trim(),
    scope: "market",
    kind,
    team,
    project: personalize ? current?.id : "",
    capabilities_only: tab === "skills",
    starred: tab === "stars",
    intent: recommend ? "recommend" : "search",
    limit: 100,
  });
  useEffect(() => {
    if (!data || !resourceId) return;
    const item = data.items.find((r: Row) => r.id === resourceId);
    if (item) {
      show(item);
      return;
    }
    let live = true;
    api("/skills?market=true&sid=" + encodeURIComponent(resourceId))
      .then((d) => {
        if (live) inspect(d);
      })
      .catch((e) => {
        if (live) report(e.message);
      });
    return () => {
      live = false;
    };
  }, [resourceId, data]);
  if (!data) return <p>{error || "正在读取市场…"}</p>;
  const items: Row[] = data.items;
  const starred = (i: Row) => stars[i.id] ?? !!i.starred;
  const resources: Row[] =
    data.resources || items.map((i) => ({ ...i, kind: "knowledge" }));
  const lookup = new Map(resources.map((r) => [r.id, r]));
  const list: Row[] =
    enabled && !found?.error
      ? (found?.hits || []).flatMap((r: Row) => {
          const item = lookup.get(r.id);
          return item && item.version === r.version
            ? [{ ...item, reasons: r.reasons }]
            : [];
        })
      : resources.filter(
          (i) =>
            (tab !== "stars" || (i.kind === "knowledge" && starred(i))) &&
            (tab !== "skills" || i.kind !== "knowledge") &&
            (!kind || i.kind === kind) &&
            (!team || i.team === team) &&
            [
              i.title,
              i.description,
              i.example,
              i.tags,
              i.owner,
              i.phases,
              types[i.kind],
            ]
              .join(" ")
              .toLowerCase()
              .includes(q.trim().toLowerCase()),
        );
  const views = [
    ["", "全部资源"],
    ...(state.skills_enabled ? [["skills", "能力资源"]] : []),
    ...(state.assistants_enabled ? [["builtin", "平台内置"]] : []),
    ["stars", "收藏的知识库"],
    ["mine", "我的申请"],
    ...(state.market_admin
      ? [
          [
            "admin",
            "市场管理" +
              (state.market_pending ? " (" + state.market_pending + ")" : ""),
          ],
        ]
      : []),
  ];
  const teams = [...new Map(resources.map((i) => [i.team, i.owner])).entries()];
  return (
    <div className="rm">
      {profile && (
        <MarketProfile
          item={profile}
          state={state}
          onChange={() => update((n) => n + 1)}
          environment={current?.id}
          close={() => preview(undefined)}
          open={(env) => {
            preview(undefined);
            if (profile.kind === "knowledge") {
              setTarget(env);
              show(profile);
            } else openCapability(profile);
          }}
        />
      )}
      {cap && (
        <CapabilityDetail
          market
          spaces={state.assistants_enabled ? state.spaces : undefined}
          detail={cap}
          refresh={refresh}
          close={() => {
            inspect(undefined);
            if (resourceId) location.hash = "market";
          }}
        />
      )}
      {entry && (
        <Detail
          entry={entry}
          initialEnvironment={target}
          state={state}
          data={data}
          close={(changed) => {
            show(undefined);
            setTarget(undefined);
            if (resourceId) location.hash = "market";
            if (changed) refresh();
          }}
        />
      )}
      {space ? (
        <>
          <div className="line">
            <h2>本空间发布</h2>
            <a href="#market">浏览资源市场 →</a>
          </div>
          {(data.managed || state.books)
            .filter((b: Row) => b.team === space.id)
            .map((b: Row) => (
              <div className="rm-managed" key={b.id}>
                <b>{b.name}</b>
                <small>
                  {b.reason
                    ? "已禁用 · " + b.reason
                    : items.find((i) => i.library === b.id)
                      ? "已上架"
                      : "未上架"}
                  {b.state === "pending"
                    ? " · 待市场审核"
                    : b.state === "rejected"
                      ? " · 市场退回"
                      : ""}
                </small>
                {!b.reason && <a href={path(b, "settings")}>发布与授权 →</a>}
              </div>
            ))}
          <h2>引用申请</h2>
        </>
      ) : (
        <>
          <header>
            <div className="line">
              <h1>资源市场</h1>
              {state.resource_directory && (
                <a href="#resources">
                  资源目录 <ArrowRight />
                </a>
              )}
              <a href="#spaces">
                管理共享空间 <ArrowRight />
              </a>
            </div>
            <p>查找已审核的知识库、Skill、Prompt、MCP 和 Agent 配置。</p>
            {tab !== "mine" && (
              <label className="rm-search">
                <Search />
                <input
                  type="search"
                  placeholder={
                    tab === "skills"
                      ? "搜索能力名称、适用场景或团队"
                      : "搜索资源名称、适用场景、团队或标签"
                  }
                  value={q}
                  maxLength={300}
                  onChange={(e) => search(e.target.value)}
                />
              </label>
            )}
            {state.resource_discovery &&
              tab !== "builtin" &&
              tab !== "admin" &&
              tab !== "mine" && (
                <div className="rd-controls">
                  {!!projects.length && (
                    <>
                      <select
                        aria-label="推荐工作环境"
                        value={personalize && current?.ipd ? current.id : ""}
                        onChange={(e) => {
                          selectEnvironment(e.target.value);
                          toggle(!!e.target.value);
                          if (!e.target.value) choose(false);
                        }}
                      >
                        <option value="">不结合工作环境</option>
                        {projects.map((x) => (
                          <option key={x.id} value={x.id}>
                            {x.name} · {x.ipd.phase}
                          </option>
                        ))}
                      </select>
                      {personalize && current?.ipd && (
                        <button
                          aria-pressed={recommend}
                          onClick={() => choose(!recommend)}
                        >
                          为我推荐
                        </button>
                      )}
                    </>
                  )}
                  <small aria-live="polite">
                    {enabled
                      ? found?.error
                        ? "检索服务不可用，使用本页关键词筛选"
                        : found
                          ? modeLabel[found.mode]
                          : "正在检索…"
                      : "支持语义检索，例如「代码风格」"}
                  </small>
                </div>
              )}
          </header>
          <nav>
            {views.map(([key, t]) => (
              <a
                className={key === tab ? "chosen" : ""}
                key={key}
                href={"#market/" + key}
              >
                {t}
              </a>
            ))}
          </nav>
        </>
      )}
      {tab === "builtin" && !space && state.assistants_enabled ? (
        <Builtins
          initialId={location.hash.split("/")[2]}
          q={q}
          spaces={state.spaces.filter(
            (s: Row) => s.kind === "shared" && s.role !== "viewer",
          )}
          refresh={refresh}
        />
      ) : tab === "admin" && !space ? (
        state.market_admin ? (
          <MarketAdmin user={state.user} query={q} refresh={refresh} />
        ) : (
          <p>仅企业管理员可以管理上架审核。</p>
        )
      ) : tab === "skills" && !data.resources ? (
        <TeamSkills market query={q} refresh={refresh} />
      ) : space || tab === "mine" ? (
        <Requests
          {...{ state, space, save, items }}
          requests={data.requests}
          open={show}
        />
      ) : (
        <>
          <div className="line">
            <b>
              {found && found.total > list.length
                ? "显示 " + list.length + " / " + found.total + " 项"
                : "共 " + list.length + " 项"}
            </b>
            {scope && (
              <small className="rp-scope">
                {current.name} ·{" "}
                {effective?.error
                  ? "环境状态读取失败"
                  : activeScope
                    ? "当前环境配置"
                    : "核对中…"}
              </small>
            )}
            {tab !== "stars" && (
              <select
                aria-label="资源类型"
                value={kind}
                onChange={(e) => setKind(e.target.value)}
              >
                <option value="">全部类型</option>
                {Object.keys(types)
                  .filter((k) => tab !== "skills" || k !== "knowledge")
                  .map((k) => (
                    <option key={k} value={k}>
                      {types[k]}
                    </option>
                  ))}
              </select>
            )}
            <select
              aria-label="筛选发布团队"
              value={team}
              onChange={(e) => filter(e.target.value)}
            >
              <option value="">全部团队</option>
              {teams.map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          {issue && <p role="alert">{issue}</p>}
          <div className="rm-grid">
            {list.map((i) => {
              if (i.kind !== "knowledge") {
                const open = () => openCapability(i);
                return (
                  <section key={i.id} className="rm-card">
                    <div className="rm-actions">
                      <b className={unified(i) ? "rp-kind" : ""}>
                        {types[i.kind]}
                      </b>
                      <small>{i.owner}</small>
                    </div>
                    <button
                      className="rm-title"
                      onClick={() => (unified(i) ? preview(i) : open())}
                    >
                      {i.title}
                    </button>
                    <p>{i.description}</p>
                    {i.reasons?.length > 0 && (
                      <small className="rd-reason">
                        {i.reasons.join(" · ")}
                      </small>
                    )}
                    <div className="rm-tags">
                      {[...i.tags.split(" "), ...(i.phases || [])]
                        .filter(Boolean)
                        .map((tag, n) => (
                          <button key={n} onClick={() => search(tag)}>
                            {tag}
                          </button>
                        ))}
                    </div>
                    <div className="line rm-foot">
                      <small>
                        {unified(i) ? "市场 " : ""}v{i.version}
                        {unified(i)
                          ? usageText(i)
                          : i.enabled === i.version
                            ? " · 已启用"
                            : ""}
                      </small>
                      <button
                        onClick={() => (unified(i) ? preview(i) : open())}
                      >
                        {unified(i) ? "版本与使用" : "查看能力"}
                        <ArrowRight />
                      </button>
                    </div>
                  </section>
                );
              }
              const book = state.books.find((b: Row) => b.id === i.library);
              const pending = data.requests.find(
                (r: Row) =>
                  r.listing === i.id && active(r) && r.applicant === state.user,
              );
              return (
                <section className="rm-card" key={i.id}>
                  <div className="rm-actions">
                    <span className="rm-icon">
                      <LibraryBig />
                    </span>
                    <small>{i.owner}</small>
                    {unified(i) && libraries.has(i.resource_id) && (
                      <small className="rp-kind">已纳入检索</small>
                    )}
                    <button
                      aria-label={"收藏 " + i.title}
                      aria-pressed={starred(i)}
                      onClick={async (e) => {
                        const el = e.currentTarget;
                        el.disabled = true;
                        try {
                          await api(root + "/" + i.id + "/star", {});
                          mark((last) => ({ ...last, [i.id]: !starred(i) }));
                        } catch (e: any) {
                          report(e.message);
                        } finally {
                          el.disabled = false;
                        }
                      }}
                    >
                      <Star fill={starred(i) ? "currentColor" : "none"} />
                    </button>
                  </div>
                  <button
                    className="rm-title"
                    onClick={() => (unified(i) ? preview(i) : show(i))}
                  >
                    {i.title}
                  </button>
                  <p>{i.description}</p>
                  {i.reasons?.length > 0 && (
                    <small className="rd-reason">{i.reasons.join(" · ")}</small>
                  )}
                  <div className="rm-tags">
                    {i.tags
                      .split(/[，,\s]+/)
                      .filter(Boolean)
                      .map((t: string, n: number) => (
                        <button key={n} onClick={() => search(t)}>
                          {t}
                        </button>
                      ))}
                  </div>
                  <div className="line rm-foot">
                    {book ? (
                      <a href={path(book)}>
                        <BookOpen />
                        打开知识库
                      </a>
                    ) : pending ? (
                      <small>
                        <Clock3 />
                        {status(pending)}
                      </small>
                    ) : (
                      <small>
                        <LockKeyhole />
                        需审批
                      </small>
                    )}
                    <button
                      onClick={() =>
                        book && unified(i) ? preview(i) : show(i)
                      }
                    >
                      {book ? "使用资源" : pending ? "查看详情" : "申请引用"}
                      <ArrowRight />
                    </button>
                  </div>
                </section>
              );
            })}
          </div>
          {!list.length && (!enabled || found) && (
            <p className="rm-empty">
              {q || team || recommend || kind
                ? "没有找到匹配的资源。"
                : tab === "stars"
                  ? "点击资源卡片上的星标即可收藏。"
                  : "还没有上架的资源。负责人可从共享空间申请上架。"}
            </p>
          )}
        </>
      )}
    </div>
  );
}
