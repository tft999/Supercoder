import { SavedNotice } from "./DeskFeedback";
import { ReviewCenter, manages } from "./ReviewCenter";
import { Draft, ReaderTools, sourceVersions } from "./ReaderTools";
import { useDesktopSpace } from "./SpaceDesktop";
import { ResourceDirectory } from "./ResourceDirectory";
import { Discovery } from "./Discovery";
import { Enterprise } from "./Enterprise";
import { Feedback, Inbox, Health } from "./Quality";
import { DeskNav } from "./DeskNav";
import { TeamSkills } from "./TeamSkills";
import { ResourceMarket, Publish } from "./ResourceMarket";
import { Workbench, SpaceHub, Personal, Tasks, remember } from "./Workbench";
import { Projects } from "./Projects";
import { KnowledgeActivity } from "./KnowledgeActivity";
import { createRoot } from "react-dom/client";
import { LibraryReader, type Filters } from "./LibraryReader";
import {
  useEffect,
  useState,
  useRef,
  type ReactNode,
  type FormEvent,
} from "react";
import { Boxes, Search, ArrowLeft, LibraryBig } from "lucide-react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import "./desk.css";

type Row = Record<string, any>;
type Run = (f: () => Promise<void>) => void;
const jump = (path = "") => {
  location.hash = path;
};
import { roleName as label, Directory, Contribute } from "./SpaceControls";
const pathOf = (i: Row) => "lib/" + i.library + "/" + i.kind + "/" + i.id;
import { api } from "./deskApi";
import { Graph, LibraryEditor } from "./LibraryEditor";
import { Importer, Outputs, Toolbox, Organize } from "./Resources";

import "./resources.css";
function fields(e: FormEvent<HTMLFormElement>) {
  e.preventDefault();
  return Object.fromEntries(new FormData(e.currentTarget));
}
function Heading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="line">
      <h1>{title}</h1>
      {children}
    </div>
  );
}
function Books({ books }: { books: Row[] }) {
  return (
    <div className="cards">
      {books.map((b) => (
        <button
          key={b.id}
          className="card"
          onClick={() => jump("lib/" + b.id + "/doc")}
        >
          <div className="line">
            <LibraryBig />
            <small>{label(b.role)}</small>
          </div>
          <strong>{b.name}</strong>
          {b.options.automation && b.options.automation !== "off" && (
            <small>
              Wiki · {b.options.automation === "auto" ? "自动发布" : "先审后发"}
            </small>
          )}
          {b.options.description && (
            <span className="excerpt">{b.options.description}</span>
          )}
          <small>
            {b.owner} · {b.docs}{" "}
            {b.options.category === "faq" ? "问答" : "文档"}{" "}
            {b.options.wiki ? " · " + b.pages + " 主题" : ""}
          </small>
        </button>
      ))}
    </div>
  );
}
function Finder({
  lid,
  books,
  active = false,
  project = "",
  spaceId = "",
  discover,
}: {
  lid: string;
  books: Row[];
  active?: boolean;
  project?: string;
  spaceId?: string;
  discover?: string;
}) {
  const cloud = books.some(
    (b) =>
      (!lid || b.id === lid) &&
      (b.options.rerank ||
        (b.options.strategy !== "keyword" &&
          b.options.embedding_model &&
          b.options.embedding_model !== "local")),
  );
  const [input, I] = useState(""),
    [submitted, S] = useState(""),
    [info, M] = useState<Row>(),
    [retry, R] = useState(0);
  const q = cloud ? submitted : input;
  const [hits, H] = useState<Row[]>(),
    [error, E] = useState("");
  useEffect(() => {
    let live = true;
    H(undefined);
    E("");
    if (!q.trim()) return;
    const timer = setTimeout(
      () =>
        api(
          "/search?explain=true&active=" +
            active +
            "&project_id=" +
            encodeURIComponent(project) +
            "&space_id=" +
            encodeURIComponent(spaceId) +
            "&lid=" +
            lid +
            "&q=" +
            encodeURIComponent(q.trim()),
        )
          .then((x) => {
            if (live) {
              H(Array.isArray(x) ? x : x.hits);
              M(x);
            }
          })
          .catch((err) => {
            if (live) E(err.message);
          }),
      250,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [lid, q, active, retry, project, spaceId]);
  return (
    <>
      <form
        className="finder"
        onSubmit={(e) => {
          e.preventDefault();
          S(input);
          R((n) => n + 1);
        }}
      >
        <Search />
        <input
          type="search"
          maxLength={200}
          value={input}
          onChange={(e) => {
            I(e.target.value);
            S("");
          }}
          placeholder={
            lid
              ? "搜索本库文档和 Wiki"
              : spaceId
                ? "搜索本空间及引用库中的文档和 Wiki"
                : active
                  ? "搜索当前环境的文档和 Wiki"
                  : "搜索所有可访问的文档和 Wiki"
          }
        />
        <button className="solid" disabled={!input.trim()}>
          检索
        </button>
      </form>
      {discover && q.trim() && <Discovery query={q} project={discover} />}
      {cloud && (
        <small>
          按回车或点击检索后，启用云端检索的库会将查询发送至硅基流动。
        </small>
      )}
      {error && <p role="alert">{error}</p>}
      {q.trim() && !error && !hits && <p>正在检索…</p>}
      {hits && (
        <>
          <h2>文档与 Wiki · {hits.length}</h2>
          <small>
            {info?.libraries} 个知识库 · {info?.elapsed_ms} ms
          </small>
          {info?.warnings?.map((w: string) => (
            <p className="issue" key={w}>
              {w}
            </p>
          ))}
          {!hits.length && (
            <>
              <p>没有匹配的文档或 Wiki。</p>
              {lid && <Feedback kind="library" id={lid} />}
            </>
          )}
          {hits.map((i) => (
            <div className="hit" key={i.id}>
              <small>
                {i.team} / {i.book}　·　{i.kind === "wiki" ? "Wiki" : "原文"} v
                {i.version}　·　综合分 {i.score}
              </small>
              <a href={"#" + pathOf(i)}>{i.title}</a>
              <p>{i.excerpt}</p>
              <Feedback kind={i.kind} id={i.id} version={i.version} />
              <details>
                <summary>查看匹配依据与关联资料</summary>
                <div className="inline wrap">
                  <small>BM25 {i.bm25}</small>
                  {i.similarity != null && (
                    <small>
                      {i.model === "local" ? "词项" : "语义"}相似度{" "}
                      {i.similarity}
                    </small>
                  )}
                  {i.rerank != null && <small>重排 {i.rerank}</small>}
                  {i.exact && <span className="state done">精确命中</span>}
                </div>
                <small>
                  第 {i.offset + 1} 字起 ·{" "}
                  {i.matched.join(" / ") || "无相同词项"}{" "}
                  {i.model && i.model !== "local" && " · " + i.model}{" "}
                  {i.rrf != null && " · RRF " + i.rrf}{" "}
                  {i.via && " · 关联加权来自 " + i.via}
                </small>
                {i.related?.map((n: Row) => (
                  <a
                    key={n.id}
                    className="chip"
                    href={"#" + pathOf({ ...n, library: i.library })}
                  >
                    {n.depth === 1 ? "直接关联" : "间接关联"} · {n.title}
                  </a>
                ))}
              </details>
            </div>
          ))}
        </>
      )}
    </>
  );
}
function Desk() {
  const desktop = useDesktopSpace();
  const [requested, R] = useState(location.hash.slice(1)),
    [rev, refresh] = useState(0),
    [state, S] = useState<Row>(),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const [receipt, setReceipt] = useState<{ message: string }>();
  useEffect(() => {
    if (!receipt) return;
    const timer = window.setTimeout(() => setReceipt(undefined), 3500);
    return () => clearTimeout(timer);
  }, [receipt]);
  const [originSpace, setOriginSpace] = useState("");
  const route = state?.loadedRoute ?? requested;
  const [path, id, section, entry] = route.split("/");
  const view = ["contexts", "projects"].includes(path) ? "environments" : path;
  const tab = section === "compose" ? "edit" : section;
  const key = section === "compose" ? undefined : entry;
  const source = section === "compose" ? entry : undefined;
  const browse = useRef(new Map<string, Row>());
  const filters = useRef<Filters>(new Map());
  const lid = view === "lib" ? id : "";
  useEffect(() => {
    const go = (event: HashChangeEvent) => {
      const [prev, from] = new URL(event.oldURL).hash.slice(1).split("/");
      const [next, to] = new URL(event.newURL).hash.slice(1).split("/");
      if (next !== "lib" || prev !== "lib" || from !== to)
        setOriginSpace(
          next === "lib" && ["space", "team"].includes(prev) ? from : "",
        );
      R(location.hash.slice(1));
      E("");
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", go);
    return () => window.removeEventListener("hashchange", go);
  }, []);
  useEffect(() => {
    let live = true;
    if (!sessionStorage.token) return;
    const [dest, target, tab, part] = requested.split("/");
    const lid = dest === "lib" ? target : "",
      key = tab === "compose" ? undefined : part;
    Promise.all([
      api(""),
      lid ? api("/" + lid + "/items") : null,
      lid && key ? api("/" + lid + "/read/" + key) : null,
    ])
      .then(([home, book, item]) => {
        if (live) {
          if (item && ["doc", "wiki"].includes(tab))
            remember(home.user, item.id);
          S({ ...home, book, item, loadedRoute: requested, loadedRev: rev });
        }
      })
      .catch((e) => {
        if (live) {
          S(undefined);
          E(e.message);
        }
      });
    return () => {
      live = false;
    };
  }, [requested, rev]);
  const run: Run = async (f) => {
    if (busy) return;
    B(true);
    setReceipt(undefined);
    E("");
    try {
      await f();
    } catch (e: any) {
      E(e.message);
    } finally {
      B(false);
    }
  };
  const save = (path: string, data: Row, next?: (r: Row) => string) =>
    run(async () => {
      const r = await api(path, data);
      if (desktop)
        setReceipt({
          message:
            path.startsWith("/environments/") && path.endsWith("/resources")
              ? "已更新当前环境的能力配置"
              : path.endsWith("/activate")
                ? "已切换网页默认环境"
                : "操作已完成",
        });
      refresh((n) => n + 1);
      if (next) jump(next(r));
    });
  const brand = (
    <div className="brand">
      <Boxes />
      Supercoder
    </div>
  );
  const notice = error && (
    <div role="alert">
      {error}
      <button onClick={() => E("")}>关闭</button>
    </div>
  );
  if (!sessionStorage.token)
    return (
      <div className="login">
        <form
          className="panel"
          onSubmit={(e) => {
            const d = fields(e);
            run(async () => {
              sessionStorage.token = (
                await api("/auth/login", { ...d, label: "web" })
              ).token;
              location.reload();
            });
          }}
        >
          {brand}
          <h1>登录工作台</h1>
          <label>
            账号
            <input name="username" autoComplete="username" required />
          </label>
          <label>
            密码
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </label>
          {notice}
          <button className="solid" disabled={busy}>
            登录
          </button>
        </form>
      </div>
    );
  if (!state)
    return (
      <main>
        {notice || "正在打开工作台…"}
        {error && <a href="#">返回工作台</a>}
      </main>
    );
  const { spaces, contexts, inbox, books, user, book, item } = state;
  if (!spaces || !state.defaults)
    return (
      <main>
        服务端为上一版，请使用新版空间服务。<a href="?legacy=1">旧版项目</a>
      </main>
    );
  const shared = spaces.filter((t: Row) => t.kind === "shared");
  const origin = book?.via?.some((g: Row) => g.team === originSpace)
    ? originSpace
    : book?.team;
  const space = spaces.find((t: Row) => t.id === (origin || id));
  const teamBooks = books.filter((b: Row) => b.team === id);
  const referenced = books
    .filter((b: Row) => b.via.some((g: Row) => g.team === id))
    .map((b: Row) => ({
      ...b,
      role: b.via.find((g: Row) => g.team === id).permission,
    }));
  const current = contexts.find((x: Row) => x.active);
  const parentLink = (
    {
      outputs: ["personal", "我的空间"],
      skills: ["personal", "我的空间"],
      feedback: ["todo", "待办"],
      tools: ["environments", "工作环境"],
    } as Record<string, string[]>
  )[view];
  const selected = books.filter(
    (b: Row) =>
      state.tools.search && b.options.agent && current.libraries.includes(b.id),
  );
  return (
    <div className="frame">
      <DeskNav state={state} view={view} space={space} current={current} />
      <main>
        {notice}
        {desktop && !error && receipt && (
          <SavedNotice
            message={receipt.message}
            dismiss={() => setReceipt(undefined)}
          />
        )}
        {(route !== requested || state.loadedRev !== rev) && (
          <div className="op-refresh" role="status" aria-label="加载中" />
        )}
        <fieldset
          aria-busy={
            desktop && (busy || route !== requested || state.loadedRev !== rev)
          }
          disabled={busy || route !== requested || state.loadedRev !== rev}
          key={route + ":" + state.loadedRev}
        >
          {parentLink && (
            <a className="back" href={"#" + parentLink[0]}>
              <ArrowLeft />
              {parentLink[1]}
            </a>
          )}
          {view === "reviews" &&
            (desktop &&
            manages(state) &&
            (id !== "market" || state.market_admin) ? (
              <ReviewCenter
                memory={browse.current}
                state={state}
                tab={id}
                save={save}
                refresh={() => refresh((n) => n + 1)}
              />
            ) : (
              <a href="#todo">当前无法访问审核中心，返回待办</a>
            ))}
          {view === "admin" &&
            (state.market_admin && state.operations ? (
              <Enterprise user={user} center={state.review_center} />
            ) : (
              <a href="#">无权访问管理中心，返回工作台</a>
            ))}
          {view === "feedback" && (
            <Inbox
              library={id}
              name={books.find((b: Row) => b.id === id)?.name}
              reload={() => refresh((n) => n + 1)}
            />
          )}
          {view === "skills" && state.skills_enabled && (
            <TeamSkills initialId={id} refresh={() => refresh((n) => n + 1)} />
          )}
          {view === "resources" &&
            state.catalog_enabled &&
            (state.resource_directory ? (
              <ResourceDirectory
                id={id}
                state={state}
                memory={browse.current}
              />
            ) : (
              <p>
                当前服务尚未启用资源目录。<a href="#market">返回资源市场</a>
              </p>
            ))}
          {view === "market" && state.catalog_enabled && (
            <ResourceMarket
              memory={browse.current}
              key={route}
              state={state}
              save={save}
              tab={id === "resource" ? "" : id}
              resourceId={id === "resource" ? section : undefined}
              refresh={() => refresh((n) => n + 1)}
            />
          )}
          {!view && (
            <Workbench state={state} books={selected} save={save}>
              <Finder
                lid=""
                books={selected}
                project={current.id}
                discover={state.resource_discovery ? current.id : undefined}
                active
              />
            </Workbench>
          )}
          {view === "personal" && <Personal state={state} tab={id} />}
          {view === "todo" && <Tasks state={state} />}
          {view === "outputs" && (
            <Outputs
              key={route}
              {...{ books, save, contexts }}
              project={id || ""}
              initial={tab}
            />
          )}
          {view === "tools" && <Toolbox {...{ state, save }} />}
          {view === "search" && (
            <>
              <div className="line">
                <Heading title="全局搜索" />
                {state.resource_directory && (
                  <a href="#resources">浏览资源目录 →</a>
                )}
              </div>
              <p>检索范围 · 所有可访问的知识库</p>
              <Finder
                lid=""
                books={books}
                discover={state.resource_discovery ? current.id : undefined}
              />
              <Books books={books} />
            </>
          )}
          {view === "environments" && (
            <Projects
              key={route}
              state={state}
              id={id}
              template={tab}
              search={(list) => (
                <Finder lid="" books={list} project={id} active />
              )}
              save={save}
            />
          )}
          {["teams", "spaces"].includes(view) && (
            <Directory {...{ shared, inbox, save }} state={state} />
          )}
          {["team", "space"].includes(view) &&
            (space ? (
              <SpaceHub
                memory={browse.current}
                key={route}
                space={space}
                tab={tab}
                projectId={tab === "ipd" ? entry : undefined}
                sectionEntry={desktop ? entry : undefined}
                refresh={() => refresh((n) => n + 1)}
                state={state}
                books={[...teamBooks, ...referenced]}
                save={save}
              >
                <Finder
                  lid=""
                  books={[...teamBooks, ...referenced]}
                  spaceId={space.id}
                />
              </SpaceHub>
            ) : (
              <a href="#">无权访问该空间，返回工作台</a>
            ))}
          {book && (
            <Library
              key={route}
              environment={current}
              catalog={state.catalog_enabled}
              filters={filters.current}
              source={source}
              space={space}
              defaults={state.defaults}
              reload={() => refresh((n) => n + 1)}
              {...{ book, books, item, tab, save, run }}
            />
          )}
        </fieldset>
      </main>
    </div>
  );
}

type Save = (path: string, data: Row, next?: (r: Row) => string) => void;
function Library({
  catalog,
  space,
  filters,
  source,
  defaults,
  reload,
  environment,
  book,
  books,
  item,
  tab,
  save,
  run,
}: {
  environment: Row;
  catalog: boolean;
  space?: Row;
  filters: Filters;
  source?: string;
  defaults: Row;
  reload: () => void;
  book: Row;
  books: Row[];
  item?: Row;
  tab: string;
  save: Save;
  run: Run;
}) {
  const desktop = useDesktopSpace();
  const prefix = "/" + book.id,
    root = "lib" + prefix + "/",
    lead = book.role === "lead";
  const maintainer =
    lead || (book.role === "member" && book.options.members_wiki);
  const editor = lead || (book.role === "member" && book.options.members_edit);
  const [checkedDocs, updateDocs] = useState<Row[]>();
  const [review, setReview] = useState<Row[]>();
  const entries: Row[] = book.items,
    docs = checkedDocs ?? entries.filter((i) => i.kind === "doc"),
    pages = entries.filter((i) => i.kind === "wiki");
  const [title, T] = useState(item?.title || ""),
    [body, W] = useState(item?.body || ""),
    [refs, F] = useState<string[]>(
      item?.refs ||
        (source && docs.some((d) => d.id === source) ? [source] : []),
    );
  const [suggestions, suggest] = useState<string[]>();
  const [merge, setMerge] = useState<Row>();
  const topic = { title, refs, version: item?.version || merge?.version || 0 };
  const related = (list: Row[]) =>
    list.filter(Boolean).map((i) => (
      <a className="chip" href={"#" + pathOf(i)} key={i.id}>
        {i.title}
      </a>
    ));
  const faq = book.options.category === "faq";
  const writable =
    lead ||
    (["member", "contribute"].includes(book.role) &&
      book.options.members_upload);
  const current = tab === "edit" ? "wiki" : tab === "add" ? "doc" : tab;
  const tabs = [
    ["doc", faq ? "问答" : "文档"],
    ...(book.options.wiki
      ? [
          ["wiki", "Wiki"],
          ["graph", "图谱"],
        ]
      : []),
    ["search", "全文检索"],
    ...(lead && defaults.operations ? [["health", "知识健康"]] : []),
    ...(lead
      ? [["settings", book.kind === "personal" ? "维护设置" : "维护与共享"]]
      : []),
  ];
  return (
    <>
      <a
        className="back"
        href={
          space ? "#space/" + space.id + (desktop ? "/books" : "") : "#search"
        }
      >
        <ArrowLeft />
        {space?.name || "全局搜索"}
      </a>
      <Heading title={book.name}>
        <small>
          {space?.id !== book.team && book.owner + " · "}
          {label(book.role)}
        </small>
      </Heading>
      <a className="rd-project" href={"#environments/" + environment.id}>
        {environment.libraries.includes(book.id) ? "已加入" : "未加入"}
        网页默认环境「{environment.name}」
      </a>
      <nav className="rd-nav">
        {tabs.map(([v, name]) => (
          <a
            className={current === v ? "chosen" : ""}
            href={"#" + root + v}
            key={v}
          >
            {name}
          </a>
        ))}
      </nav>
      {tab === "health" && lead && <Health book={book} reload={reload} />}
      {item && ["doc", "wiki"].includes(tab) && defaults.operations && (
        <Feedback kind={item.kind} id={item.id} version={item.version} />
      )}
      {defaults.models && !item && ["search", "wiki", "doc"].includes(tab) && (
        <KnowledgeActivity book={book} tab={tab} reload={reload} />
      )}
      {tab === "graph" && book.options.wiki && <Graph book={book} />}
      {tab === "search" && (
        <>
          <Finder lid={book.id} books={books} />
          <details className="rd-details">
            <summary>检索配置</summary>
            <p>
              {
                (
                  {
                    keyword: "关键词",
                    vector: "向量",
                    hybrid: "混合匹配",
                  } as Row
                )[book.options.strategy]
              }{" "}
              {book.options.strategy !== "keyword" &&
                book.options.embedding_model !== "local" &&
                book.options.embedding_model}{" "}
              · 每块 {book.options.size} 字 · 重叠 {book.options.overlap} 字 ·
              最低分 {book.options.threshold} · 最多 {book.options.limit} 条
            </p>
          </details>
        </>
      )}
      {tab === "settings" && lead && (
        <>
          <div className="panel">
            <div className="line">
              <h3>{faq ? "问答库" : "文档库"}</h3>
              <LibraryEditor
                defaults={defaults}
                space={{ kind: book.kind, name: book.owner }}
                book={book}
                done={reload}
              />
            </div>
            <p>{book.options.description || "暂无描述"}</p>
            {book.options.wiki && (
              <>
                <h4>
                  Wiki Maintainer ·{" "}
                  {book.options.mode === "manual" ? "手动维护" : "草稿确认"}
                </h4>
                <pre>{book.prompt}</pre>
              </>
            )}
          </div>
          {book.kind === "shared" && book.options.allow_share && (
            <>
              {catalog && <Publish book={book} save={save} />}
              <h2>跨空间共享</h2>
              <p>
                对方空间所有成员将能读取本库全部文档、Wiki
                和历史版本，包括之后新增的内容。
              </p>
              <form
                className="inline"
                onSubmit={(e) => {
                  const d = fields(e);
                  if (confirm("确定向 " + d.team + " 共享完整知识库？"))
                    save(prefix + "/share", { ...d, enabled: true });
                }}
              >
                <input
                  required
                  name="team"
                  placeholder="目标共享空间完整名称"
                />
                <select name="permission" aria-label="共享权限">
                  <option value="reader">只读</option>
                  <option value="contribute">允许成员投稿</option>
                </select>
                <button className="solid">确认共享</button>
              </form>
              {book.grants.map((g: Row) => (
                <div className="line panel" key={g.name}>
                  {g.name} · {label(g.permission)} {g.actor && " · " + g.actor}
                  <button
                    onClick={() =>
                      confirm(
                        "撤销「" +
                          g.name +
                          "」的共享？失去最后一条授权的成员将同时移除环境中的引用。",
                      ) &&
                      save(prefix + "/share", { team: g.name, enabled: false })
                    }
                  >
                    撤销共享
                  </button>
                </div>
              ))}
            </>
          )}
        </>
      )}
      {tab === "add" && writable && <Importer {...{ book, books }} />}
      {tab === "edit" && maintainer && book.options.wiki && (
        <form
          className="panel"
          onSubmit={(e) => {
            e.preventDefault();
            save(
              prefix + "/pages",
              {
                ...topic,
                body,
                ...(desktop && book.reader_revisions
                  ? { source_versions: sourceVersions(refs, docs) }
                  : {}),
              },
              (r) => root + "wiki/" + r.id,
            );
          }}
        >
          <h3>{item || merge ? "修订主题" : "新建 Wiki 主题"}</h3>
          <input
            value={title}
            onChange={(e) => T(e.target.value)}
            required
            readOnly={!!item || !!merge}
            placeholder="主题名称"
          />
          <b>选择来源文档 · {refs.length}</b>
          <div className="checks">
            {docs.map((d) => (
              <label key={d.id}>
                <input
                  type="checkbox"
                  checked={refs.includes(d.id)}
                  onChange={(e) => {
                    suggest(undefined);
                    F(
                      e.target.checked
                        ? [...refs, d.id]
                        : refs.filter((k) => k !== d.id),
                    );
                  }}
                />
                {refs.includes(d.id) && "[" + (refs.indexOf(d.id) + 1) + "] "}
                {d.title}
                {desktop && (
                  <small>
                    v{d.version}{" "}
                    {item?.evidence?.some((r: Row) => r.id === d.id && r.stale)
                      ? " · 原文已更新"
                      : ""}
                  </small>
                )}
              </label>
            ))}
          </div>
          {desktop && book.reader_revisions && (
            <>
              <button
                type="button"
                onClick={() =>
                  run(async () => {
                    const latest = (await api(prefix + "/items")).items.filter(
                      (d: Row) => d.kind === "doc",
                    );
                    setReview(latest);
                  })
                }
              >
                重新核对来源
              </button>
              {review && (
                <div className="rt-basis">
                  {refs.map((id) => {
                    const current = review.find((d) => d.id === id);
                    const old = docs.find((d) => d.id === id);
                    return (
                      <div key={id}>
                        {old?.title} · v{old?.version} →{" "}
                        {current ? (
                          <a
                            href={"#" + root + "doc/" + id}
                            target="_blank"
                            rel="noopener"
                          >
                            v{current.version} · 打开原文
                          </a>
                        ) : (
                          "来源已不可用，请取消勾选"
                        )}
                      </div>
                    );
                  })}
                  <button
                    type="button"
                    disabled={refs.some(
                      (id) => !review.some((d) => d.id === id),
                    )}
                    onClick={() => {
                      updateDocs(review);
                      setReview(undefined);
                    }}
                  >
                    已核对，使用这些版本
                  </button>
                </div>
              )}
            </>
          )}
          {!docs.length && <a href={"#" + root + "add"}>请先添加文档</a>}
          <button
            type="button"
            className="outline"
            disabled={!refs.length || !title.trim()}
            onClick={() =>
              run(async () => {
                const res = await api(prefix + "/extract", topic);
                W((old: string) =>
                  [old, res.body].filter(Boolean).join("\n\n"),
                );
              })
            }
          >
            追加匹配的原文摘录
          </button>
          {book.provider && book.options.mode === "assisted" ? (
            <>
              <p>
                {book.provider}{" "}
                模型将读取维护提示词和所选资料。建议主题时还会发送本库主题标题，生成草稿时还会发送该主题已发布的正文。草稿会替换编辑框内容。
              </p>
              {!item && !merge && (
                <>
                  <button
                    type="button"
                    className="outline"
                    disabled={!refs.length}
                    onClick={() =>
                      run(async () =>
                        suggest(
                          (await api(prefix + "/suggest", { refs })).topics,
                        ),
                      )
                    }
                  >
                    根据资料建议主题
                  </button>
                  {suggestions && (
                    <div className="suggestions">
                      {!suggestions.length &&
                        "本次未发现合适主题，可手工填写。"}
                      {suggestions.map((name) => {
                        const existing = pages.find((p) => p.title === name);
                        return (
                          <button
                            key={name}
                            type="button"
                            className="chip"
                            onClick={() => {
                              if (!existing) {
                                T(name);
                                return;
                              }
                              if (
                                body &&
                                !confirm("载入已有主题会替换编辑框内容，继续？")
                              )
                                return;
                              run(async () => {
                                const prior = await api(
                                  prefix + "/read/" + existing.id,
                                );
                                setMerge(prior);
                                T(prior.title);
                                W(prior.body);
                                F([
                                  ...new Set<string>([...prior.refs, ...refs]),
                                ]);
                              });
                            }}
                          >
                            {existing ? "修订 · " : "新建 · "}
                            {name}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </>
              )}
              <button
                className="outline"
                type="button"
                disabled={!refs.length || !title.trim()}
                onClick={() =>
                  run(async () => {
                    W((await api(prefix + "/preview", topic)).body);
                  })
                }
              >
                用 Wiki Maintainer 生成草稿
              </button>
            </>
          ) : (
            <p>
              {book.options.mode === "manual"
                ? "本库采用手动维护。"
                : "当前未配置模型。"}
              原文摘录仅按主题关键词匹配，不执行维护提示词。请按照下列团队要求整理后发布。
              <br />
              {book.prompt}
            </p>
          )}
          {desktop ? (
            <Draft
              value={body}
              original={item?.body || merge?.body || ""}
              change={W}
              wiki
            />
          ) : (
            <>
              <textarea
                required
                value={body}
                onChange={(e) => W(e.target.value)}
                placeholder="Markdown 正文。使用 [[主题名]] 链接其他 Wiki 页面。"
              />
              {body && (
                <details>
                  <summary>预览正文</summary>
                  <Markdown
                    remarkPlugins={[gfm]}
                    skipHtml
                    disallowedElements={["img"]}
                  >
                    {body}
                  </Markdown>
                </details>
              )}
            </>
          )}
          <button disabled={!refs.length || !!review} className="solid">
            确认发布
          </button>
        </form>
      )}
      {(tab === "doc" || (tab === "wiki" && book.options.wiki)) && (
        <LibraryReader
          tools={
            desktop && item ? (
              <ReaderTools
                {...{ book, item, docs, editor, maintainer, save, reload }}
                contribute={
                  !faq && book.kind === "personal" && item.kind === "doc" ? (
                    <Contribute
                      {...{ books, item, save }}
                      expanded
                      checkedVersion={book.reader_revisions}
                    />
                  ) : undefined
                }
              />
            ) : undefined
          }
          {...{
            book,
            docs,
            pages,
            item,
            tab,
            maintainer,
            writable,
            save,
            filters,
          }}
        >
          {item && (
            <>
              {item.kind === "doc" && (editor || item.url || item.original) && (
                <details className="rd-details">
                  <summary>
                    资料操作
                    {editor ? (desktop ? " · 编辑分类" : " · 修订与分类") : ""}
                  </summary>
                  <Organize
                    {...{ item, book, save }}
                    classificationOnly={desktop}
                  />
                </details>
              )}
              {!desktop &&
                !faq &&
                book.kind === "personal" &&
                item.kind === "doc" && (
                  <Contribute {...{ books, item, save }} />
                )}
              {!desktop && item.history.length > 0 && (
                <details className="rd-details">
                  <summary>版本历史 · {item.history.length}</summary>
                  {item.history.map((h: Row) => (
                    <details key={h.version}>
                      <summary>
                        v{h.version} · {h.author} · {h.updated}
                      </summary>
                      <pre>{h.body}</pre>
                      {related(
                        h.refs.map((k: string) => docs.find((d) => d.id === k)),
                      )}
                      {(item.kind === "wiki" ? maintainer : editor) && (
                        <button
                          onClick={() =>
                            confirm("以此历史内容发布新版本？") &&
                            (item.kind === "doc"
                              ? save(prefix + "/revise/" + item.id, {
                                  version: item.version,
                                  body: h.body,
                                })
                              : save(prefix + "/pages", {
                                  ...topic,
                                  body: h.body,
                                  refs: h.refs,
                                }))
                          }
                        >
                          恢复此版本
                        </button>
                      )}
                    </details>
                  ))}
                </details>
              )}
            </>
          )}
        </LibraryReader>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Desk />);
