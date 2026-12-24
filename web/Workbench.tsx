import { SkillDatasets } from "./SkillDatasets";
import { ProjectIndex, SpacePeople, useDesktopSpace } from "./SpaceDesktop";
import { Discovery } from "./Discovery";
import { SpaceProject } from "./SpaceProject";
import { QualityCenter } from "./QualityCenter";
import { TeamSkills } from "./TeamSkills";
import { ResourceMarket } from "./ResourceMarket";
import { useEffect, useState, useRef, type ReactNode } from "react";
import {
  BookOpen,
  LibraryBig,
  Database,
  FileText,
  ArrowUpRight,
  ArrowRight,
  ChevronRight,
  NotebookPen,
  FolderOpen,
  FilePlus2,
  Settings2,
  Users,
  Layers3,
  Clock3,
  Inbox,
  BriefcaseBusiness,
} from "lucide-react";
import { api, type Row } from "./deskApi";
import { Members, roleName } from "./SpaceControls";
import { Recommendations } from "./Projects";
import { LibraryEditor } from "./LibraryEditor";
import "./workbench.css";

type Props = {
  state: Row;
  books: Row[];
  save: (path: string, data: Row, next?: (r: Row) => string) => void;
  children: ReactNode;
};
const link = (b: Row, tab = "doc") => "#lib/" + b.id + "/" + tab;
const short = (date: string) => date?.slice(5, 16);
const localKey = (user: string) => "supercoder:opened:" + user;
function historyIds(user: string): string[] {
  try {
    const a = JSON.parse(localStorage.getItem(localKey(user)) || "[]");
    return Array.isArray(a)
      ? a.filter((x) => typeof x === "string").slice(0, 12)
      : [];
  } catch {
    return [];
  }
}
export function remember(user: string, id: string) {
  try {
    localStorage.setItem(
      localKey(user),
      JSON.stringify(
        [id, ...historyIds(user).filter((x) => x !== id)].slice(0, 12),
      ),
    );
  } catch {}
}
function useOverview(user: string, space = "", project = "") {
  const [data, set] = useState<Row>(),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    const params = new URLSearchParams(
      space
        ? { space_id: space }
        : { opened: historyIds(user).join(","), project_id: project },
    );
    api("/overview?" + params)
      .then((v) => {
        if (live) set(v);
      })
      .catch((e) => {
        if (live)
          fail(
            e.message === "Not Found"
              ? "当前服务版本不支持工作台概览，请更新后端。"
              : e.message,
          );
      });
    return () => {
      live = false;
    };
  }, [user, space, project]);
  return { data, error };
}
function Records({
  list,
  books,
  empty,
}: {
  list: Row[];
  books: Row[];
  empty: string;
}) {
  return (
    <div className="wb-records">
      {list.map((i) => {
        const book = books.find((b) => b.id === i.library);
        if (!book) return null;
        return (
          <a
            className="wb-entry"
            key={i.id}
            href={link(book, i.kind) + "/" + i.id}
          >
            <span className={"wb-icon " + i.kind}>
              {i.kind === "wiki" ? <BookOpen /> : <FileText />}
            </span>
            <span>
              <b>{i.title}</b>
              <small>
                {book.owner} / {book.name} · {i.author}
              </small>
            </span>
            <time title={"更新于 " + i.updated}>{short(i.updated)}</time>
          </a>
        );
      })}
      {!list.length && <p className="wb-empty">{empty}</p>}
    </div>
  );
}
function QuickNote({ books }: { books: Row[] }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, fail] = useState(""),
    [busy, set] = useState(false);
  if (!books.length) return null;
  return (
    <>
      <button className="solid" onClick={() => dialog.current?.showModal()}>
        <NotebookPen />
        写笔记
      </button>
      <dialog
        ref={dialog}
        className="wb-note"
        aria-label="新建私人笔记"
        onCancel={(e) => {
          if (busy) e.preventDefault();
        }}
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget),
              lib = String(fd.get("library"));
            set(true);
            fail("");
            try {
              const r = await api("/" + lib + "/documents", {
                title: fd.get("title"),
                body: fd.get("body"),
              });
              location.hash = "lib/" + lib + "/doc/" + r.id;
            } catch (e: any) {
              fail(e.message);
            } finally {
              set(false);
            }
          }}
        >
          <h3>
            <NotebookPen />
            私人笔记
          </h3>
          <input
            required
            autoFocus
            name="title"
            maxLength={150}
            placeholder="笔记标题"
            aria-label="笔记标题"
          />
          <textarea
            required
            name="body"
            placeholder="记下排查过程、结论或下一步…"
            aria-label="笔记内容"
          />
          <label>
            保存到
            <select name="library">
              {books.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                  {b.options.automation !== "off" ? " · 已启用云端整理" : ""}
                </option>
              ))}
            </select>
          </label>
          <small>仅自己可见。保存后可从笔记详情贡献到共享空间。</small>
          {error && <p role="alert">{error}</p>}
          <div className="line">
            <button
              type="button"
              disabled={busy}
              onClick={() => dialog.current?.close()}
            >
              取消
            </button>
            <button className="solid" disabled={busy}>
              保存笔记
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
function Pending({
  state,
  data,
  full,
}: {
  state: Row;
  data?: Row;
  full?: boolean;
}) {
  const desktop = useDesktopSpace();
  const quality = desktop
    ? state.spaces.flatMap((space: Row) =>
        (space.quality_work || []).map((task: Row) => ({
          ...task,
          space: space.name,
        })),
      )
    : [];
  const skills = state.spaces.filter((t: Row) => t.skill_reviews > 0);
  const reviews = state.spaces.filter((t: Row) => t.reviews > 0);
  const pending = state.spaces.filter((t: Row) =>
    t.pending.some((r: Row) => r.kind === "apply"),
  );
  const drafts = state.books.filter((b: Row) => data?.stats[b.id]?.drafts);
  if (
    !state.feedback_pending &&
    !state.market_pending &&
    !state.inbox.length &&
    !pending.length &&
    !drafts.length &&
    !quality.length &&
    !skills.length &&
    !reviews.length
  )
    return full ? (
      <div className="wb-box">
        <p>{data ? "当前没有待处理事项。" : "正在检查待办…"}</p>
      </div>
    ) : null;
  return (
    <div className="wb-box">
      <h2>
        <Inbox />
        待处理
        {!full && (
          <a href="#todo">
            全部待办 <ArrowRight />
          </a>
        )}
      </h2>
      {state.feedback_pending > 0 && (
        <a href="#feedback" className="wb-entry">
          处理与复核反馈 · {state.feedback_pending}
          <ChevronRight />
        </a>
      )}
      {state.market_pending > 0 && (
        <a href="#market/admin" className="wb-entry">
          市场上架审核 · {state.market_pending}
          <ChevronRight />
        </a>
      )}
      {state.inbox.length > 0 && (
        <a href="#spaces" className="wb-entry">
          空间邀请与申请 · {state.inbox.length}
          <ChevronRight />
        </a>
      )}
      {quality.map((t: Row) => (
        <a
          className="wb-entry"
          key={t.id}
          href={"#space/" + t.team + "/quality/" + t.id}
        >
          {t.space} ·{" "}
          {t.action === "review"
            ? "复核治理结果"
            : t.action === "reassign"
              ? "重新指派"
              : "处理治理任务"}{" "}
          · {t.name} v{t.version}
          <ChevronRight />
        </a>
      ))}
      {skills.map((t: Row) => (
        <a
          key={"skill" + t.id}
          className="wb-entry"
          href={"#space/" + t.id + (desktop ? "/skills/pending" : "/skills")}
        >
          {t.name} · {t.skill_reviews} 项能力待审核
          <ChevronRight />
        </a>
      ))}
      {reviews.map((t: Row) => (
        <a
          key={"market" + t.id}
          href={"#space/" + t.id + "/market"}
          className="wb-entry"
        >
          {t.name} · {t.reviews} 份资源申请
          <ChevronRight />
        </a>
      ))}
      {pending.map((s: Row) => (
        <a key={s.id} className="wb-entry" href={"#space/" + s.id + "/members"}>
          {s.name} · 审核加入申请
          <ChevronRight />
        </a>
      ))}
      {drafts.map((b: Row) => (
        <a className="wb-entry" key={b.id} href={link(b, "wiki")}>
          {b.name} · {data?.stats[b.id].drafts} 篇 Wiki 待审
          <ChevronRight />
        </a>
      ))}
    </div>
  );
}
export function Tasks({ state }: { state: Row }) {
  const { data, error } = useOverview(
    state.user,
    "",
    state.contexts.find((x: Row) => x.active).id,
  );
  return (
    <div className="wb">
      <header className="line">
        <h1>待办</h1>
        {state.operations && (
          <a href="#feedback">
            反馈与工单 <ArrowRight />
          </a>
        )}
      </header>
      {error && <p role="alert">{error}</p>}
      <Pending state={state} data={data} full={!error} />
      <div className="wb-tags">
        {!state.inbox.length && <a href="#spaces">空间邀请与申请</a>}
        {state.catalog_enabled && <a href="#market/mine">我的市场申请</a>}
      </div>
    </div>
  );
}

export function Personal({ state, tab }: { state: Row; tab?: string }) {
  const own = state.books.filter((b: Row) => b.kind === "personal");
  const mine = tab === "mine";
  return (
    <div className="wb">
      <header className="line">
        <h1>我的空间</h1>
        <QuickNote
          books={own.filter((b: Row) => b.options.category === "document")}
        />
      </header>
      <div className="wb-grid">
        <section className="wb-box">
          <h2>
            <LibraryBig />
            私人知识库
          </h2>
          {own.map((book: Row) => (
            <a className="wb-entry" key={book.id} href={link(book)}>
              <span className="wb-icon">
                <BookOpen />
              </span>
              <span>{book.name}</span>
              <ChevronRight />
            </a>
          ))}
          {state.spaces
            .filter((s: Row) => s.kind === "personal")
            .map((s: Row) => (
              <a
                key={s.id}
                href={"#space/" + s.id + "/books"}
                className="wb-more"
              >
                管理私人知识库 <ArrowRight />
              </a>
            ))}
        </section>
        <section className="wb-box">
          <h2>
            <Layers3 />
            个人资源
          </h2>
          {state.skills_enabled && (
            <a className="wb-entry" href="#skills">
              我的能力
              {state.skill_updates > 0 &&
                " · " + state.skill_updates + " 项更新"}
              <ChevronRight />
            </a>
          )}
          <a className="wb-entry" href="#outputs">
            工作成果 <ChevronRight />
          </a>
        </section>
      </div>
      <section className="wb-box wb-personal">
        <div className="wb-tabs">
          <a aria-current={!mine ? "page" : undefined} href="#personal">
            我的收藏
          </a>
          <a aria-current={mine ? "page" : undefined} href="#personal/mine">
            我的贡献
          </a>
        </div>
        <Records
          list={mine ? state.mine : state.stars}
          books={state.books}
          empty={
            mine
              ? "还没有可见的贡献记录。"
              : "在文档或 Wiki 上点亮星标，收藏后可从这里打开。"
          }
        />
      </section>
    </div>
  );
}

export function Workbench({ state, books, save, children }: Props) {
  const current = state.contexts.find((x: Row) => x.active);
  const { data, error } = useOverview(state.user, "", current.id);
  const [feed, choose] = useState("");
  const outputs: Row[] | undefined = data?.outputs;
  const own = state.books.filter(
    (b: Row) => b.kind === "personal" && b.options.category === "document",
  );
  const recent = (data?.recent || state.recent).slice(0, 8);
  const tab =
    feed ||
    ((data ? data.opened.length : historyIds(state.user).length && !error)
      ? "opened"
      : "recent");
  const list =
    tab === "opened"
      ? data?.opened || []
      : tab === "recent"
        ? recent
        : state[tab];
  const phaseResources: Row[] =
    state.spaces
      .find((s: Row) => s.id === current.ipd?.team)
      ?.projects?.find((p: Row) => p.id === current.ipd?.project_id)
      ?.suggestions || [];
  const project = "#environments/" + current.id;
  const team = state.spaces.find((s: Row) => s.id === current.ipd?.team);
  const out = "#outputs/" + current.id;
  const skills = (state.effective_skills || state.active_skills || []).filter(
    (s: Row) => !s.project || s.project === current.id,
  );
  return (
    <div className="wb">
      <header className="line">
        <div>
          <small>
            {new Date().toLocaleDateString("zh-CN", {
              month: "long",
              day: "numeric",
              weekday: "long",
            })}
            　·　{state.user}
          </small>
          <h1>我的工作台</h1>
        </div>
        <div className="wb-actions">
          <a className="outline" href={out + "/new"}>
            <FilePlus2 />
            登记成果
          </a>
          <QuickNote books={own} />
        </div>
      </header>
      <section className="wb-project">
        <div className="line">
          <div className="wb-actions">
            <FolderOpen />
            <small>当前环境</small>
            <select
              aria-label="切换网页默认环境"
              value={current.id}
              onChange={(e) =>
                save("/contexts/" + e.target.value + "/activate", {})
              }
            >
              {state.contexts.map((x: Row) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          </div>
          <a href={project}>
            <Settings2 />
            管理工作环境
          </a>
        </div>
        {state.operations && (
          <div className="wb-tags">
            {current.ipd && (
              <a
                href={
                  "#space/" +
                  current.ipd.team +
                  "/ipd/" +
                  current.ipd.project_id
                }
              >
                {team && team.name + " / "}
                {current.ipd.name} · {current.ipd.phase} · {current.ipd.status}{" "}
                →
              </a>
            )}
            {!current.ipd && <small>未关联团队项目</small>}
            <a href={project}>{books.length} 个知识库</a>
            <a
              href={project}
              title={skills
                .map((s: Row) => s.name + " v" + s.version)
                .join("、")}
            >
              {skills.length} 项能力
            </a>
            {phaseResources.length > 0 && (
              <a
                href={
                  "#space/" +
                  current.ipd.team +
                  "/ipd/" +
                  current.ipd.project_id
                }
                title={phaseResources.map((r) => r.name).join("、")}
              >
                阶段推荐 · {phaseResources.length} 项
              </a>
            )}
          </div>
        )}
        <div className="wb-scope">
          <span>检索范围 · 当前环境</span>
          <a href="#search">
            切换到全局搜索 <ArrowRight />
          </a>
        </div>
        {books.length ? (
          children
        ) : (
          <p>
            此环境尚未启用知识库。<a href={project}>配置检索范围 →</a>
          </p>
        )}
        {!!books.length && !state.operations && (
          <div className="wb-tags">
            <small>环境知识库</small>
            {books.slice(0, 5).map((b) => (
              <a key={b.id} href={link(b)}>
                <LibraryBig />
                {b.name}
              </a>
            ))}
            {books.length > 5 && <a href={project}>另 {books.length - 5} 个</a>}
          </div>
        )}
      </section>
      {current.ipd && state.resource_discovery && (
        <Discovery project={current.id} />
      )}
      <div className="wb-grid">
        <section className="wb-box">
          <h2>
            <Clock3 />
            继续工作
          </h2>
          <div className="wb-tabs">
            {[
              ["opened", "最近浏览"],
              ["recent", "最新动态"],
              ["stars", "我的收藏"],
              ["mine", "我的贡献"],
            ].map(([v, t]) => (
              <button
                key={v}
                aria-pressed={tab === v}
                onClick={() => choose(v)}
              >
                {t}
              </button>
            ))}
          </div>
          <small className="wb-caption">
            {tab === "opened"
              ? "此浏览器 · 按访问顺序排列"
              : "所有可访问空间"}{" "}
          </small>
          {error && <p role="alert">{error}</p>}
          <Records
            books={state.books}
            list={list}
            empty={
              tab === "opened" && !data && !error
                ? "正在读取浏览记录…"
                : tab === "opened"
                  ? "在此浏览器打开的文档与 Wiki 会显示在这里。"
                  : tab === "stars"
                    ? "点击文档或 Wiki 的星标即可收藏。"
                    : "还没有相关内容。"
            }
          />
        </section>
        <div className="wb-side">
          <Pending state={state} data={data} />
          <section className="wb-box">
            <h2>
              <BriefcaseBusiness />
              环境成果
              <a href={out}>
                全部 <ArrowRight />
              </a>
            </h2>
            {error ? (
              <a href={out}>打开环境成果</a>
            ) : !outputs ? (
              <p>读取中…</p>
            ) : outputs.length ? (
              outputs.map((i) => (
                <a key={i.id} className="wb-entry" href={out + "/" + i.id}>
                  <span className="wb-icon file">
                    <FileText />
                  </span>
                  <span>
                    <b>{i.name}</b>
                    <small>
                      v{i.version} · {i.task || short(i.created)}
                    </small>
                  </span>
                  <ChevronRight />
                </a>
              ))
            ) : (
              <div className="wb-empty">
                此环境还没有成果。<a href={out + "/new"}>登记第一份成果</a>
              </div>
            )}
          </section>
          <section className="wb-box">
            <h2>
              <Layers3 />
              共享空间
              <a href="#spaces">
                管理 <ArrowRight />
              </a>
            </h2>
            {state.spaces
              .filter((s: Row) => s.kind === "shared")
              .map((s: Row) => (
                <a
                  className="wb-entry"
                  key={s.id}
                  href={"#space/" + s.id + "/overview"}
                >
                  <span className="avatar">{s.name[0]}</span>
                  <span>
                    <b>{s.name}</b>
                    <small>
                      {s.members.length} 位成员 · {roleName(s.role)}
                    </small>
                  </span>
                  <ChevronRight />
                </a>
              ))}
            <a className="wb-more" href="#spaces">
              创建或加入空间
            </a>
          </section>
        </div>
      </div>
    </div>
  );
}

export function SpaceHub({
  memory,
  refresh,
  state,
  books,
  save,
  children,
  space,
  tab,
  projectId,
  sectionEntry,
}: Props & {
  space: Row;
  tab: string;
  projectId?: string;
  sectionEntry?: string;
  memory: Map<string, Row>;
  refresh: () => void;
}) {
  const { data, error } = useOverview(state.user, space.id);
  const [scope, filter] = useState("all"),
    [q, set] = useState(""),
    [order, sort] = useState("recent");
  const desktop = useDesktopSpace();
  const shared = space.kind === "shared",
    lead = space.role === "lead";
  const quality =
    desktop &&
    shared &&
    state.quality_center_enabled &&
    (lead || space.role === "member");
  const hasProjects = space.projects?.some((p: Row) => p.enabled);
  const tabs = [
    ...(shared ? [["overview", "概览"]] : []),
    ...(state.ipd_enabled && shared && (lead || hasProjects)
      ? [["ipd", hasProjects ? "项目" : "项目设置"]]
      : []),
    ["books", "知识库"],
    ...(shared && state.skills_enabled
      ? [
          [
            "skills",
            "能力资源" +
              (space.skill_reviews ? " (" + space.skill_reviews + ")" : ""),
          ],
        ]
      : []),
    ...(quality ? [["quality", "质量中心"]] : []),
    ["recent", "最近更新"],
    ...(state.catalog_enabled && shared && lead
      ? [
          [
            "market",
            "发布与审批" + (space.reviews ? " (" + space.reviews + ")" : ""),
          ],
        ]
      : []),
    ...(shared
      ? [
          ["members", "成员与权限"],
          ...(lead && !hasProjects ? [["repo", "仓库推荐"]] : []),
        ]
      : []),
  ];
  const requested = desktop && shared && tab === "evolution" ? "overview" : tab;
  const active = tabs.some(([v]) => v === requested)
    ? requested
    : hasProjects
      ? "ipd"
      : "books";
  const root = "#space/" + space.id + "/";
  const direct = books.filter((b) => b.team === space.id);
  const referenced = books.length - direct.length;
  const stats = (b: Row) => data?.stats[b.id] || {};
  const filtered = books
    .filter(
      (b) =>
        (scope === "all" ||
          (scope === "local"
            ? b.team === space.id
            : scope === "ref"
              ? b.team !== space.id
              : b.options.wiki)) &&
        [b.name, b.owner, b.options.description]
          .join(" ")
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    )
    .sort((a, b) =>
      order === "recent"
        ? (stats(b).updated || "").localeCompare(stats(a).updated || "")
        : a.name.localeCompare(b.name, "zh"),
    );
  const updates = active === "overview" && (
    <section className="wb-box">
      <h2>
        <Clock3 />
        最近更新
        <a href={root + "recent"}>
          全部 <ArrowRight />
        </a>
      </h2>
      <Records
        list={data?.recent.slice(0, 5) || []}
        books={books}
        empty={data ? "暂无更新。" : error ? "" : "正在读取…"}
      />
    </section>
  );
  return (
    <div className="wb">
      <header className="line">
        <div className="wb-actions">
          <span className="wb-space-icon">
            {shared ? <Users /> : <LibraryBig />}
          </span>
          <div>
            <a className="wb-parent" href={shared ? "#spaces" : "#personal"}>
              {shared ? "共享空间" : "我的空间"} <ChevronRight />
            </a>
            <h1>{space.name}</h1>
            <small>
              {shared
                ? (space.owner === state.user
                    ? "所有者"
                    : roleName(space.role)) +
                  " · " +
                  space.members.length +
                  " 位成员"
                : "仅自己可见"}
              　·　{books.length} 个知识库
            </small>
          </div>
        </div>
        {lead && active === "books" && (
          <LibraryEditor
            space={space}
            defaults={state.defaults}
            done={(r) => (location.hash = link(r))}
          />
        )}
      </header>
      <nav className="wb-nav">
        {tabs.map(([k, t]) => (
          <a
            key={k}
            aria-current={active === k ? "page" : undefined}
            className={active === k ? "chosen" : ""}
            href={root + (desktop && k === "ipd" ? "ipd/list" : k)}
          >
            {t}
            {k === "members" && space.pending.length > 0
              ? " (" + space.pending.length + ")"
              : ""}
          </a>
        ))}
      </nav>
      {error && <p role="alert">{error}</p>}
      {active === "overview" && (
        <div className={desktop ? "sd-overview" : "wb-grid"}>
          <div className={desktop ? "sd-stack" : "sd-flat"}>
            {desktop ? (
              state.ipd_enabled && (
                <ProjectIndex {...{ space, state, memory }} />
              )
            ) : (
              <section className="wb-box">
                <h2>
                  <FolderOpen />
                  空间项目
                  {state.ipd_enabled && lead && (
                    <a href={root + "ipd/new"}>
                      新建项目 <ArrowRight />
                    </a>
                  )}
                </h2>
                {state.ipd_enabled && hasProjects ? (
                  space.projects
                    .filter((p: Row) => p.enabled)
                    .map((p: Row) => (
                      <a
                        className="wb-entry"
                        key={p.id}
                        href={root + "ipd/" + p.id}
                      >
                        <span className="wb-icon">
                          <FolderOpen />
                        </span>
                        <span>
                          <b>{p.name}</b>
                          <small>
                            {p.phase} · {p.status} · 负责人 {p.manager}
                          </small>
                        </span>
                        <ChevronRight />
                      </a>
                    ))
                ) : (
                  <p className="wb-empty">暂无可查看的项目。</p>
                )}
              </section>
            )}
            {desktop && updates}
          </div>
          <div className={desktop ? "sd-stack" : "sd-flat"}>
            {desktop && <SpacePeople {...{ space, state, roleName }} />}
            <section className={desktop ? "wb-box sd-resources" : "wb-box"}>
              <h2>
                <Layers3 />
                空间资源
              </h2>
              <a className="wb-entry" href={root + "books"}>
                <LibraryBig />
                <span>
                  知识库
                  <small>
                    本空间 {direct.length} 个 · 外部引用 {referenced} 个
                  </small>
                </span>
                <ChevronRight />
              </a>
              {state.skills_enabled && (
                <a className="wb-entry" href={root + "skills"}>
                  <Layers3 />
                  <span>能力资源</span>
                  <ChevronRight />
                </a>
              )}
              {quality && (
                <a className="wb-entry" href={root + "quality"}>
                  <ArrowUpRight />
                  <span>资源质量中心</span>
                  <ChevronRight />
                </a>
              )}
              {quality && state.datasets_enabled && (
                <a className="wb-entry" href={root + "quality/datasets"}>
                  <Database />
                  <span>评测集</span>
                  <ChevronRight />
                </a>
              )}
              {state.catalog_enabled && lead && (
                <a className="wb-entry" href={root + "market"}>
                  <ArrowUpRight />
                  <span>发布与审批</span>
                  <ChevronRight />
                </a>
              )}
            </section>
          </div>
          {!desktop && updates}
        </div>
      )}
      {active === "ipd" &&
        (projectId === "list" ||
        (desktop && !projectId && space.projects?.length > 1) ? (
          <ProjectIndex {...{ space, state, memory }} />
        ) : (
          <SpaceProject
            {...{ state, books, space, save, refresh, projectId }}
          />
        ))}
      {active === "skills" && (
        <TeamSkills
          initialId={desktop && sectionEntry?.startsWith("improve-") ? sectionEntry.slice(8) : undefined}
          pendingOnly={desktop && lead && sectionEntry === "pending"}
          space={space}
          assistants={state.assistants_enabled}
          refresh={refresh}
        />
      )}
      {active === "quality" && state.datasets_enabled && (
        <div className="ds-tabs" role="navigation" aria-label="质量中心导航">
          <a aria-current={sectionEntry!=="datasets"?"page":undefined} href={root+"quality"}>质量概览与任务</a>
          <a aria-current={sectionEntry==="datasets"?"page":undefined} href={root+"quality/datasets"}>评测集</a>
        </div>
      )}
      {active === "quality" && sectionEntry==="datasets" && state.datasets_enabled ? (
        <SkillDatasets team={space.id} />
      ) : active === "quality" && (
        <QualityCenter
          taskId={sectionEntry}
          key={space.id}
          space={space}
          user={state.user}
          refresh={refresh}
        />
      )}
      {active === "market" && (
        <ResourceMarket {...{ state, space, save, refresh }} />
      )}
      {active === "books" && (
        <>
          {books.length > 0 && data && children}
          <div className="wb-filter">
            <div className="wb-tabs">
              {[
                ["all", "全部", books.length],
                ...(shared
                  ? [
                      ["local", "本空间", direct.length],
                      ["ref", "外部引用", referenced],
                    ]
                  : []),
                [
                  "wiki",
                  "已启用 Wiki",
                  books.filter((b) => b.options.wiki).length,
                ],
              ].map(([v, t, n]) => (
                <button
                  key={v}
                  aria-pressed={scope === v}
                  onClick={() => filter(String(v))}
                >
                  {t} {n}
                </button>
              ))}
            </div>
            <input
              type="search"
              placeholder="筛选库名、来源或描述"
              aria-label="筛选知识库"
              value={q}
              onChange={(e) => set(e.target.value)}
            />
            <select
              aria-label="知识库排序"
              value={order}
              onChange={(e) => sort(e.target.value)}
            >
              <option value="recent">最近更新</option>
              <option value="name">按名称</option>
            </select>
          </div>
          <div className="wb-box wb-libraries">
            {filtered.map((b) => {
              const ref = b.team !== space.id;
              const writable =
                b.role === "lead" ||
                (["contribute", "member"].includes(b.role) &&
                  b.options.members_upload);
              const wiki = b.options.wiki,
                faq = b.options.category === "faq";
              return (
                <section key={b.id} className="wb-library">
                  <div className="wb-actions">
                    <span className={"wb-icon " + (ref ? "wiki" : "")}>
                      {ref ? <ArrowUpRight /> : <LibraryBig />}
                    </span>
                    <div>
                      <a className="wb-title" href={link(b)}>
                        {b.name}
                      </a>
                      <small>
                        {ref ? b.owner + " · " : ""}
                        {roleName(b.role)}
                        {stats(b).updated
                          ? "　更新于 " + short(stats(b).updated)
                          : ""}
                      </small>
                    </div>
                  </div>
                  <div className="wb-actions wb-counts">
                    <a href={link(b)}>
                      {b.docs} {faq ? "问答" : "文档"}
                    </a>
                    {wiki && <a href={link(b, "wiki")}>{b.pages} Wiki</a>}
                    {stats(b).drafts > 0 && (
                      <a className="wb-review" href={link(b, "wiki")}>
                        {stats(b).drafts} 待审
                      </a>
                    )}
                  </div>
                  <div className="wb-actions wb-controls">
                    {writable && (
                      <a href={link(b, "add")}>
                        <FilePlus2 />
                        {faq ? "添加问答" : "添加资料"}
                      </a>
                    )}
                    {b.role === "lead" && !ref && (
                      <a
                        href={link(b, "settings")}
                        aria-label={"设置 " + b.name}
                      >
                        <Settings2 />
                      </a>
                    )}
                    <a href={link(b)} aria-label={"进入 " + b.name}>
                      <ChevronRight />
                    </a>
                  </div>
                  {b.options.description && (
                    <small className="wb-description">
                      {b.options.description}
                    </small>
                  )}
                </section>
              );
            })}
            {!filtered.length && (
              <p className="wb-empty">
                {!books.length
                  ? lead
                    ? "创建第一个知识库，开始整理资料。"
                    : "空间还没有知识库。"
                  : "没有匹配项，请更换筛选条件。"}
              </p>
            )}
          </div>
          {data?.recent.length > 0 && (
            <>
              <div className="line wb-sub">
                <h2>空间动态</h2>
                <a href={root + "recent"}>
                  查看更新 <ArrowRight />
                </a>
              </div>
              <div className="wb-box">
                <Records
                  list={data?.recent.slice(0, 4)}
                  books={books}
                  empty=""
                />
              </div>
            </>
          )}
        </>
      )}
      {active === "recent" && (
        <div className="wb-box">
          <h2>
            <Clock3 />
            最近更新
          </h2>
          <Records
            books={books}
            list={data?.recent || []}
            empty={data ? "空间暂无更新。" : "读取中…"}
          />
        </div>
      )}
      {active === "members" && (
        <Members space={space} user={state.user} save={save} />
      )}
      {active === "repo" && (
        <Recommendations
          space={space}
          books={books}
          groups={state.recommendations || []}
          save={save}
        />
      )}
    </div>
  );
}
