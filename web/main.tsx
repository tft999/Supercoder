import { request as api } from "./deskApi";
import { TaskSkills, TaskSummary, EventFilter } from "./TaskRecord";
import { useDesktopSpace } from "./SpaceDesktop";
import { ProjectRaw, SkillSpace } from "./Spaces";
import { Dashboard, Center, overview } from "./Workspace";
import { WorkReview } from "./WorkReview";
import { SkillLibrary } from "./SkillLibrary";
import { Decision, AdminReviews, SkillHub, References } from "./Market";
import { ReviewSettings } from "./SkillReview";
import { Learning } from "./Learning";
import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import Markdown from "react-markdown";
import {
  Layers,
  Database,
  Library,
  ChartColumn,
  FolderOpen,
  Store,
  ShieldCheck,
  LayoutDashboard,
  BookOpen,
  Blocks,
  ListChecks,
  Share2,
  Settings,
  Bell,
  Search,
  LogOut,
  Plus,
  ArrowRight,
  FlaskConical,
} from "lucide-react";
import "./style.css";
import { WikiText } from "./WikiText";

const WikiGraph = React.lazy(() => import("./WikiGraph"));

type Row = Record<string, any>;
const workshop = location.port === "8031",
  params = new URLSearchParams(location.search);
const nav = [
  workshop ? "工作台" : "项目概览",
  "项目 Wiki",
  "项目技能",
  "工作记录",
  "引用知识",
  "项目设置",
  "审核中心",
  "资源市场",
  "平台审批记录",
  "我的工作台",
  "项目 Raw",
  "技能空间",
  "效果分析",
];
const icons = [
  FolderOpen,
  BookOpen,
  Blocks,
  ListChecks,
  Share2,
  Settings,
  ListChecks,
  Store,
  ShieldCheck,
  LayoutDashboard,
  Database,
  Library,
  ChartColumn,
];
const routes = [
  "",
  "wiki",
  "skills",
  "records",
  "references",
  "settings",
  "reviews",
  "market",
  "admin",
  "home",
  "raw",
  "space",
  "analysis",
];
const title = (
  <div className="brand">
    <Layers />
    Supercoder
  </div>
);
const states: Record<string, string> = {
  done: "已完成",
  open: "进行中",
  passed: "通过",
  failed: "未通过",
  draft: "草稿",
  reviewed: "已审核",
  owner: "负责人",
  member: "成员",
  reviewer: "审核人",
  published: "已发布",
  preview: "待审核",
  accepted: "已接受",
  rejected: "已退回",
  proposed: "已提案",
  found: "待决定",
  cite: "已引用",
  derive: "已派生",
  skip: "已跳过",
  pending: "待处理",
  unverified: "未验证",
  legacy: "历史记录",
  collecting: "收集中",
  applied: "已写入",
  skipped: "已跳过",
  excluded: "不参与沉淀",
};
const label = (s: string) => states[s] || s;
function TaskEvidence({ path }: { path: string }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  return (
    <details
      onToggle={async (e) => {
        if (!e.currentTarget.open || text) return;
        setError("");
        try {
          const data = await api(path);
          let value = data.text;
          try {
            const event = JSON.parse(value);
            if (typeof event.content === "string") value = event.content;
          } catch {
            /* Truncated JSON is still readable as plain text. */
          }
          setText(value + (data.truncated ? "（已截断）" : "") || "空记录");
        } catch (reason) {
          setError((reason as Error).message);
        }
      }}
    >
      <summary>查看 Raw</summary>
      <pre className="whitespace-pre-wrap break-all max-h-80 overflow-auto">
        {error || text || "加载中…"}
      </pre>
    </details>
  );
}
function Diff({ value }: { value: string }) {
  return (
    <pre>
      {value?.split("\n").map((l, i) => (
        <div
          key={i}
          className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : ""}
        >
          {l || " "}
        </div>
      ))}
    </pre>
  );
}
function Details({ data, name = "查看详情" }: { data: any; name?: string }) {
  return (
    <details>
      <summary>{name}</summary>
      <pre>{JSON.stringify(data, null, 2)}</pre>
    </details>
  );
}
function Login() {
  const [error, set] = useState("");
  return (
    <main className="login">
      <section>
        {title}
        <h1>{workshop ? "HTTP 实训" : "登录团队工作台"}</h1>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              const res = await api("/auth/login", {
                ...Object.fromEntries(new FormData(e.currentTarget)),
                label: "web",
              });
              sessionStorage.token = res.token;
              location.reload();
            } catch (e) {
              set("登录失败，请检查账号和密码。连续失败后请稍候再试。");
            }
          }}
        >
          <label>
            账号
            <input
              name="username"
              autoComplete="username"
              required
              defaultValue={workshop ? "demo" : "admin"}
            />
          </label>
          <label>
            密码
            <input
              type="password"
              name="password"
              autoComplete="current-password"
              required
            />
          </label>
          <button className="primary">
            登录 <ArrowRight />
          </button>
        </form>
        <p>
          {error ||
            (workshop
              ? "本机密码见 .runtime/workshop/demo.password"
              : "首次启动时在终端设置管理员密码。")}
        </p>
      </section>
    </main>
  );
}
function App() {
  const taskDesktop = useDesktopSpace() && !workshop;
  const [desk, setDesk] = useState<Row>();
  const [admin, setAdmin] = useState(false);
  const [user, U] = useState(""),
    [projects, P] = useState<Row[]>([]),
    [pid, I] = useState(""),
    [tab, T] = useState(
      !workshop && params.get("tab") === "space"
        ? 11
        : !workshop && params.get("tab") === "raw"
          ? 10
          : !workshop && params.get("tab") === "analysis"
            ? 12
            : !workshop &&
                (params.get("tab") === "home" ||
                  (!params.has("project") &&
                    !params.has("tab") &&
                    !params.has("task")))
              ? 9
              : params.has("market")
                ? 7
                : params.get("tab") === "admin"
                  ? 8
                  : params.get("tab") === "reviews"
                    ? 6
                    : params.get("tab") === "market"
                      ? 7
                      : params.get("tab") === "records"
                        ? 3
                        : params.get("tab") === "references"
                          ? 4
                          : params.has("task")
                            ? 3
                            : params.get("tab") === "wiki"
                              ? 1
                              : params.get("tab") === "skills"
                                ? 2
                                : params.get("tab") === "settings"
                                  ? 5
                                  : 0,
    ),
    [query, Q] = useState(""),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const [data, D] = useState<Row>({}),
    [detail, F] = useState<Row>({
      marketId: params.get("market"),
      skillId: params.get("candidate"),
      submit: params.has("submit"),
    }),
    [form, H] = useState(""),
    [code, C] = useState(""),
    [mode, M] = useState("正文");
  const base = "/projects/" + pid,
    get = (path: string) => api(base + path);
  const {
    tasks = [],
    pages = [],
    skills = [],
    activity = [],
    queue = [],
    access = {},
    reuse = [],
    shares = [],
    lab,
    candidates = [],
  } = data;
  const reviews = queue.filter((r: Row) =>
    [
      "wiki_review",
      "awaiting_validation",
      "validation_failed",
      "awaiting_gate",
      "awaiting_review",
    ].includes(r.state),
  );
  const todo = workshop
    ? Number(!!lab?.current?.preview)
    : (desk?.items.length ?? reviews.length);
  const globalTab = [6, 8, 9, 11].includes(tab);
  const currentRole = projects.find((p:Row)=>p.id===pid)?.my_role;
  const managesProjects = projects.some((p:Row)=>["owner","reviewer"].includes(p.my_role));
  const authorized = ["owner", "reviewer"].includes(access.role);
  const match = (r: Row) =>
    [r.title, r.description, r.body, r.alias, r.method, r.id]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase());
  async function run(fn: () => Promise<any>) {
    if (busy) return;
    B(true);
    E("");
    try {
      await fn();
    } catch (e) {
      E(String((e as Error).message));
    } finally {
      B(false);
    }
  }
  async function init(id = "") {
    const who = await api("/auth/whoami");

    const platform = !workshop && who.role === "admin";
    setAdmin(platform);
    if (!platform && tab === 8) T(0);
    const p = await api("/projects");
    if (
      platform &&
      !id &&
      !params.has("project") &&
      !params.has("task") &&
      !params.has("tab")
    )
      T(6);
    U(who.username);
    P(p);
    I(
      p.find((x: Row) => x.id === (id || params.get("project")))?.id ||
        p[0]?.id ||
        "",
    );
  }
  async function reloadDesk() {
    setDesk(await overview(api, user, admin));
    if (pid && !globalTab) await refresh();
  }
  useEffect(() => {
    if (!user || workshop || (!globalTab && desk)) return;
    let active = true;
    const load = () =>
      overview(api, user, admin)
        .then((d) => {
          if (active) setDesk(d);
        })
        .catch((e) => {
          if (active) E(e.message);
        });
    load();
    const timer = setInterval(() => {
      if (!document.hidden && [6, 9].includes(tab)) load();
    }, 60000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [projects, user, admin, tab]);
  async function refresh() {
    const access = await get("/sharing");
    const [
      tasks,
      pages,
      skill,
      activity,
      queue,
      reuse,
      shares,
      lab,
      candidates,
      market,
    ] = await Promise.all([
      get("/tasks"),
      get("/wiki/pages"),
      get("/skills"),
      get("/activity?limit=12"),
      ["owner", "reviewer"].includes(access.role) ? get("/improvements") : [],
      get("/reuse"),
      get("/shares"),
      workshop ? api("/workshop", { action: "dashboard" }) : null,
      get("/candidates"),
      !workshop && access.role ? get("/market") : null,
    ]);
    if (lab && lab.project_id !== pid && !params.has("project")) {
      await init(lab.project_id);
      return;
    }
    D({
      tasks,
      pages,
      skills: skill.active,
      reviewOptions: skill.review_options,
      dynamicAvailable: skill.dynamic_available,
      impact: skill.impact,
      activity,
      queue,
      access,
      reuse,
      shares,
      lab,
      candidates,
      market,
    });
  }
  useEffect(() => {
    run(() => init());
  }, []);
  useEffect(() => {
    if (pid && !globalTab)
      run(async () => {
        await refresh();
        const tid = params.get("task");
        if (tid && pid === params.get("project")) await task(tid);
        const pageId = params.get("page");
        if (
          pageId &&
          pid === params.get("project") &&
          !tid &&
          params.get("tab") === "wiki"
        )
          await page(pageId);
      });
  }, [pid, globalTab]);
  useEffect(() => {
    if (globalTab || !pid || busy || !data.access) return;
    const timer = setInterval(
      async () => {
        if (document.hidden) return;
        try {
          if (workshop) {
            const s = await api("/workshop", { action: "dashboard" });
            if (JSON.stringify(s) !== JSON.stringify(lab)) await refresh();
          } else if (authorized) {
            const q = await get("/improvements");
            if (JSON.stringify(q) !== JSON.stringify(queue)) await refresh();
          }
        } catch (e) {
          E((e as Error).message);
        }
      },
      lab?.phase === "preparing" ? 1000 : 10000,
    );
    return () => clearInterval(timer);
  }, [pid, data, busy, globalTab]);
  function go(n: number) {
    if (n === 11 || tab === 11) {
      location.assign(
        n === 11
          ? "/?tab=space"
          : [6, 8, 9].includes(n)
            ? "/?tab=" + routes[n]
            : "/?project=" + pid + "&tab=" + routes[n],
      );
      return;
    }
    T(n);
    F({});
    H("");
    M("正文");
    Q("");
    E("");
    params.delete("task");
    params.delete("page");
    params.delete("market");
    history.replaceState(
      {},
      "",
      [6, 8, 9].includes(n)
        ? "/?tab=" + routes[n]
        : pid
          ? "/?project=" + pid + (n ? "&tab=" + routes[n] : "")
          : "/",
    );
  }
  async function task(id: string) {
    const path = "/tasks/" + id;
    const record = await get(path + "/record").catch(async (error: Row) => {
      // A running older service may already be serving the rebuilt Web assets.
      if (error.status !== 404) throw error;
      const [trace, proposals] = await Promise.all([
        get(path + "/trace"),
        get(path + "/digest"),
      ]);
      return { trace, proposals };
    });
    go(3);
    F(record);
    history.replaceState({}, "", "/?project=" + pid + "&task=" + id);
  }
  function openTaskPage(id: string) {
    run(async () => {
      go(1);
      await page(id);
      history.replaceState({}, "", `/?project=${pid}&tab=wiki&page=${id}`);
    });
  }
  async function page(id: string, raw = "") {
    const path = "/wiki/pages/" + id;
    const [doc, evo, stats] = await Promise.all([
      get(path),
      get(path + "/evolution?raw_id=" + raw),
      workshop ? [] : get("/reuse-stats"),
    ]);
    F({ doc, evo, stats });
    document.querySelector(".wikiPaper")?.scrollTo(0, 0);
    M(raw ? "来源证据" : "正文");
  }
  async function mutate(path: string, body: Row, method = "POST") {
    await api(base + path, body, method);
    await refresh();
    H("");
    F({});
    Q("");
  }
  function submit(fn: (v: Row) => Promise<any>) {
    return (ev: React.FormEvent<HTMLFormElement>) => {
      ev.preventDefault();
      const obj = Object.fromEntries(new FormData(ev.currentTarget));
      run(() => fn(obj));
    };
  }
  function labAction(action: string) {
    run(async () => {
      const result = await api("/workshop", {
        action,
        preview_id:
          action === "new" ? lab.project_id : lab.current?.preview?.id || "",
      });
      if (action === "new") {
        location.replace("/?project=" + result.project_id);
        return;
      }
      await refresh();
    });
  }
  const c = lab?.current,
    doc = detail.doc,
    tr = detail.trace;
  const empty = <p className="empty">暂无记录</p>;
  const list = (rows: Row[], fn: (r: Row, i: number) => React.ReactNode) =>
    rows.length ? rows.map(fn) : empty;
  const search = (
    <div className="search">
      <Search />
      <input
        placeholder="搜索任务、Wiki 和技能"
        value={query}
        onChange={(e) => Q(e.target.value)}
      />
    </div>
  );
  const taskList = (rows: Row[]) =>
    list(rows, (r) => (
      <button key={r.id} className="row" onClick={() => run(() => task(r.id))}>
        <span>
          {r.title}
          <small>
            {r.owner} · {r.created_at?.slice(0, 16).replace("T", " ")}
          </small>
        </span>
        <em>
          {r.status === "open" && r.desktop_state === "paused"
            ? "已暂停 · 可继续"
            : label(r.status)}
        </em>
      </button>
    ));
  const pagesList = (rows: Row[]) =>
    list(rows, (r) => (
      <button
        key={r.id}
        className={doc?.id === r.id ? "row active" : "row"}
        onClick={() =>
          run(async () => {
            if (tab !== 1 || query) go(1);
            await page(r.id);
          })
        }
      >
        {r.title}
        <small>r{r.revision}</small>
      </button>
    ));
  const skillList = (rows: Row[]) =>
    list(rows, (r) => (
      <details key={r.candidate_id}>
        <summary>
          {r.title} · {r.stale ? "待更新" : "生效中"} · {r.digest?.slice(0, 8)}
        </summary>
        <Markdown>{r.body}</Markdown>
      </details>
    ));
  return (
    <div className="shell">
      <aside>
        {title}
        <div className="caption">工作空间</div>
        {(workshop
          ? [0, 1, 2, 3, 4, 5]
          : [9, 6, 0, 3, 10, 1, 4, 2, 12, 5, 11, 7, ...(admin ? [8] : [])]
        ).map((i) => {
          if (!projects.length && ![9, 6, 8, 11].includes(i)) return null;
          if (!workshop && !admin && !managesProjects && i===6) return null;
          if (!workshop && [5,10,12].includes(i) && currentRole==="member") return null;
          if ([10, 12].includes(i) && data.access && !authorized) return null;
          const Icon = icons[i] || (i === 7 ? Blocks : ListChecks);
          return (
            <React.Fragment key={i}>
              {!workshop && i === 0 && <div className="caption">项目空间</div>}
              {!workshop && i === 11 && <div className="caption">团队技能</div>}
              {i === 8 && <div className="caption">平台管理</div>}
              <button
                className={tab === i ? "active" : ""}
                onClick={() => go(i)}
              >
                <Icon />
                {nav[i]}
                {i === 6 && !!todo && <em>{todo}</em>}
              </button>
            </React.Fragment>
          );
        })}
        <footer>
          {!workshop && <a href="/">新版工作台</a>}
          <strong>{user}</strong>
          <button
            title="退出登录"
            onClick={() =>
              run(async () => {
                await api("/auth/logout", {});
                sessionStorage.clear();
                location.reload();
              })
            }
          >
            <LogOut />
            退出
          </button>
        </footer>
      </aside>
      <main>
        <header>
          {globalTab ? (
            <strong>
              {tab === 11
                ? "团队技能"
                : tab === 8
                  ? "平台管理"
                  : "个人工作空间"}{" "}
              · {user}
            </strong>
          ) : (
            <>
              <strong>{tab === 7 ? "采用到项目" : "项目"}</strong>
              <select
                aria-label="切换项目"
                disabled={busy}
                value={pid}
                onChange={(e) => {
                  const target = [7, 3, 1, 10, 2, 4, 12, 5].includes(tab)
                    ? tab
                    : 0;
                  location.assign(
                    "/?project=" +
                      e.target.value +
                      "&tab=" +
                      routes[target] +
                      (detail.marketId && target === 7
                        ? "&market=" + detail.marketId
                        : ""),
                  );
                }}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              {!workshop && (
                <button title="新建项目" onClick={() => H("新建项目")}>
                  <Plus />
                </button>
              )}
              {tab !== 7 && search}
              <button title="待审核" onClick={() => go(workshop ? 0 : 6)}>
                <Bell />
                {todo || ""}
              </button>
            </>
          )}
        </header>
        <article>
          {error && (
            <div className="error" role="alert">
              {error}
              <button
                onClick={() =>
                  run(globalTab ? reloadDesk : pid ? refresh : () => init())
                }
              >
                重新加载
              </button>
            </div>
          )}
          <fieldset disabled={busy}>
            {tab === 9 && (
              <>
                <div className="heading">
                  <h1>我的工作台</h1>
                  <button className="primary" onClick={() => H("新建项目")}>
                    <Plus />
                    新建项目
                  </button>
                </div>
                <Dashboard canReview={admin || managesProjects} d={desk} go={go} pid={pid} projects={projects} />
              </>
            )}
            {tab === 11 && (
              <SkillSpace
                desk={desk}
                api={api}
                run={run}
                busy={busy}
                reload={reloadDesk}
              />
            )}
            {tab === 6 && !workshop && (admin || managesProjects) && (
              <Center
                d={desk}
                Diff={Diff}
                Decision={Decision}
                c={{ user, api, run, reload: reloadDesk }}
              />
            )}
            {admin && tab === 8 && (
              <AdminReviews c={{ user, api, run, busy, error: E }} />
            )}
            {![6, 8, 11].includes(tab) &&
              (form || (!pid && user && !workshop && tab !== 9)) && (
                <section>
                  <h2>{form || "创建第一个项目"}</h2>
                  <form
                    onSubmit={submit(async (v) => {
                      if (form === "新建任务") {
                        await mutate("/tasks", { ...v, owner: user });
                        go(3);
                      } else {
                        const p = await api("/projects", { ...v, owner: user });
                        location.assign("/?project=" + p.project.id);
                      }
                    })}
                  >
                    <input
                      name={form === "新建任务" ? "title" : "name"}
                      placeholder="名称"
                      required
                    />
                    <textarea name="description" placeholder="目标和要求" />
                    {form === "新建任务" && (
                      <select name="knowledge_mode">
                        <option value="auto">自动选择技能</option>
                        <option value="wiki">仅 Wiki</option>
                        <option value="skills">固定技能</option>
                      </select>
                    )}
                    <div className="flex gap-2">
                      <button className="primary">创建</button>
                      {pid && (
                        <button type="button" onClick={() => H("")}>
                          取消
                        </button>
                      )}
                    </div>
                  </form>
                </section>
              )}
            {!globalTab && pid && data.access && (
              <>
                <div className="heading">
                  <h1>{query ? "搜索结果" : nav[tab]}</h1>
                  {!query && [0, 3].includes(tab) && !workshop && (
                    <button className="primary" onClick={() => H("新建任务")}>
                      <Plus />
                      新建任务
                    </button>
                  )}
                </div>
                {query ? (
                  <>
                    <section>
                      <h2>任务</h2>
                      {taskList(tasks.filter(match))}
                    </section>
                    <section>
                      <h2>Wiki</h2>
                      {pagesList(pages.filter(match))}
                    </section>
                    <section>
                      <h2>技能</h2>
                      {skillList(skills.filter(match))}
                    </section>
                  </>
                ) : (
                  <>
                    {tab === 10 && authorized && (
                      <ProjectRaw
                        bindings={data.market?.bindings || []}
                        catalog={desk?.catalog || []}
                        key={pid}
                        {...{ base, api, user, pages, tasks, run, busy }}
                      />
                    )}
                    {[10, 12].includes(tab) && !authorized && (
                      <section>仅项目负责人和审核人可查看此内容。</section>
                    )}
                    {tab === 12 && authorized && (
                      <WorkReview
                        key={pid}
                        pid={pid}
                        api={api}
                        refreshKey={data}
                        name={projects.find((p: Row) => p.id === pid)?.name}
                      />
                    )}
                    {tab === 0 && (
                      <>
                        {!workshop && (
                          <div className="deskStats">
                            {[
                              [
                                ListChecks,
                                "工作记录",
                                tasks.filter((t: Row) => t.task_kind === "work")
                                  .length,
                                3,
                              ],
                              [BookOpen, "项目 Wiki", pages.length, 1],
                              [Blocks, "已启用技能", skills.length, 2],
                            ].map(([Icon, label, count, n]: any) => (
                              <button key={n} onClick={() => go(n)}>
                                <Icon />
                                <span>
                                  {label}
                                  <b>{count}</b>
                                </span>
                                <ArrowRight />
                              </button>
                            ))}
                          </div>
                        )}
                        {!workshop && authorized && (
                          <Learning
                            key={pid}
                            base={base}
                            api={api}
                            owner={access.role === "owner"}
                            compact
                          />
                        )}
                        {lab && lab.project_id === pid && (
                          <section className="lab">
                            <div className="heading">
                              <h2>
                                <FlaskConical />
                                {lab.task || "实训完成"}
                              </h2>
                              <em>HTTP 实训 · {lab.stage || 4} / 4</em>
                            </div>
                            <p>{lab.requirement || lab.message}</p>
                            {lab.phase === "preparing" ? (
                              <p>工作结果已保存，正在后台整理证据…</p>
                            ) : lab.phase === "finished" ? (
                              <>
                                <p>
                                  {
                                    Object.values(
                                      lab.completed.at(-1).tests,
                                    ).filter((t: any) => t.passed).length
                                  }{" "}
                                  / 3 项盲验通过
                                </p>
                                <button onClick={() => labAction("new")}>
                                  另开一次实训
                                </button>
                              </>
                            ) : c.preview ? (
                              <>
                                <h3>请审核本轮改动</h3>
                                <p>{c.preview.note}</p>
                                <Diff value={c.preview.diff} />
                                <Details
                                  name="策略和验证范围"
                                  data={c.suggestion || c.preview}
                                />
                                <div className="flex gap-2">
                                  <button
                                    className="primary"
                                    onClick={() =>
                                      labAction(
                                        c.suggestion ? "review" : "approve",
                                      )
                                    }
                                  >
                                    {c.suggestion
                                      ? "通过并验证 6 项用例"
                                      : "确认当前提案"}
                                  </button>
                                  <button onClick={() => labAction("reject")}>
                                    退回
                                  </button>
                                </div>
                              </>
                            ) : (
                              <button
                                className="primary"
                                onClick={() => labAction("work")}
                              >
                                {c.id ? "重新整理" : "执行本轮"}
                                <ArrowRight />
                              </button>
                            )}
                            {c?.tests && (
                              <Details name="查看请求证据" data={c.tests} />
                            )}
                            {lab.completed.map((r: Row) => (
                              <div className="row" key={r.title}>
                                {r.title}
                                <strong>
                                  {r.total
                                    ? r.before +
                                      " → " +
                                      r.after +
                                      " / " +
                                      r.total
                                    : "已完成"}
                                </strong>
                              </div>
                            ))}
                          </section>
                        )}
                        {!!data.market?.matches.length && (
                          <section>
                            <h2>可参考的市场技能</h2>
                            {data.market.matches.map((s: Row) => (
                              <button
                                className="row"
                                key={s.id}
                                onClick={() => {
                                  go(7);
                                  F({ marketId: s.id });
                                }}
                              >
                                <span>
                                  {s.title} · v{s.number}
                                  <small>
                                    {s.project} · 匹配 {s.matched.join("、")}
                                  </small>
                                </span>
                                查看并选择引用 <ArrowRight />
                              </button>
                            ))}
                          </section>
                        )}
                        <div className="columns">
                          <div>
                            <section>
                              <h2>
                                当前项目任务{" "}
                                <button onClick={() => go(3)}>
                                  全部 <ArrowRight />
                                </button>
                              </h2>
                              {tasks.length ? (
                                taskList(
                                  tasks
                                    .filter(
                                      (t: Row) =>
                                        workshop || t.task_kind === "work",
                                    )
                                    .slice(0, 5),
                                )
                              ) : (
                                <p>
                                  创建任务后，在 DeepSeek Harness 的 Team
                                  Project 中说明你要完成的工作。
                                </p>
                              )}
                            </section>
                            <section>
                              <h2>团队动态</h2>
                              {list(activity, (r) => (
                                <div className="row" key={r.id}>
                                  <span>
                                    {r.actor} · {r.detail || r.action}
                                    <small>{r.created_at}</small>
                                  </span>
                                </div>
                              ))}
                            </section>
                          </div>
                          <div>
                            <section>
                              <h2>项目知识</h2>
                              {["项目 Wiki", "项目能力", "引用知识"].map(
                                (s, i) => (
                                  <button
                                    className="row"
                                    key={s}
                                    onClick={() => go([1, 2, 4][i])}
                                  >
                                    {s}
                                    <strong>
                                      {
                                        [
                                          pages.length,
                                          skills.length,
                                          reuse.length +
                                            (data.market?.refs.length || 0),
                                        ][i]
                                      }
                                    </strong>
                                  </button>
                                ),
                              )}
                            </section>
                          </div>
                        </div>
                      </>
                    )}

                    {tab === 1 && (
                      <div
                        className={
                          doc
                            ? "reader wikiReader reading"
                            : "reader wikiReader"
                        }
                      >
                        <section className="wikiCatalog">
                          <h2>
                            目录 <em>{pages.length}</em>
                            {doc && (
                              <button onClick={() => F({})}>返回全图</button>
                            )}
                          </h2>
                          {pagesList(pages)}
                        </section>
                        {doc && (
                          <section className="wikiPaper" key={doc.id}>
                            <h2>
                              {doc.title} <em>r{doc.revision}</em>
                            </h2>
                            <div className="flex flex-wrap gap-1">
                              {["正文", "修订历史", "来源证据", "申请共享"].map(
                                (s) => (
                                  <button
                                    key={s}
                                    className={s === mode ? "active" : ""}
                                    onClick={() => M(s)}
                                  >
                                    {s}
                                  </button>
                                ),
                              )}
                            </div>
                            {mode === "正文" && (
                              <div className="md">
                                <WikiText
                                  body={doc.body}
                                  pages={pages}
                                  open={(id) => run(() => page(id))}
                                />
                                <References data={data} doc={doc} />
                                {doc.review_note && (
                                  <p>复核意见 · {doc.review_note}</p>
                                )}
                                {detail.stats
                                  ?.filter((x: Row) =>
                                    shares.some(
                                      (s: Row) =>
                                        s.page_id === doc.id &&
                                        s.asset_id === x.asset_id &&
                                        s.version === x.version,
                                    ),
                                  )
                                  .map((x: Row) => (
                                    <p key={x.asset_id + x.version}>
                                      共享 v{x.version} · 引用或衍生 {x.adopted}{" "}
                                      次 · 成功反馈 {x.successes} 次 · 失败反馈{" "}
                                      {x.failures} 次
                                    </p>
                                  ))}
                                <h3>关联技能与复用</h3>
                                {list(
                                  candidates.filter((x: Row) =>
                                    x.page_ids?.includes(doc.id),
                                  ),
                                  (x) => {
                                    const v = data.market?.submissions.find(
                                      (a: Row) => a.candidate_id === x.id,
                                    )?.version_id;
                                    const s = desk?.catalog.find((a: Row) =>
                                      a.versions.some((b: Row) => b.id === v),
                                    );
                                    return (
                                      <button
                                        className="row"
                                        key={x.id}
                                        onClick={() => {
                                          if (s)
                                            location.assign(
                                              "/?tab=space&skill=" + s.id,
                                            );
                                          else {
                                            go(2);
                                            F({ skillId: x.id });
                                          }
                                        }}
                                      >
                                        {x.title}
                                        <small>
                                          {s
                                            ? s.projects +
                                              " 个关联项目 · 查看演化"
                                            : "查看项目技能"}
                                        </small>
                                      </button>
                                    );
                                  },
                                )}
                              </div>
                            )}
                            {mode === "修订历史" &&
                              detail.evo.versions.map((r: Row) => (
                                <details key={r.revision}>
                                  <summary>
                                    r{r.revision} · {r.task || "文档修订"}{" "}
                                    {r.date}
                                  </summary>
                                  <p>{r.reason}</p>
                                  <Diff value={r.diff || r.body} />
                                </details>
                              ))}
                            {mode === "来源证据" && (
                              <>
                                {list(detail.evo.sources, (r) => (
                                  <button
                                    key={r.id}
                                    className="row"
                                    onClick={() =>
                                      run(() => page(doc.id, r.id))
                                    }
                                  >
                                    {r.label}
                                    <small>{r.cited ? "已引用" : "关联"}</small>
                                  </button>
                                ))}
                                {detail.evo.selected && (
                                  <pre>{detail.evo.selected.text}</pre>
                                )}
                              </>
                            )}
                            {mode === "申请共享" && (
                              <form
                                onSubmit={submit(async (v) => {
                                  await mutate("/shares", {
                                    ...v,
                                    page_id: doc.id,
                                    base_revision: doc.revision,
                                  });
                                  go(4);
                                })}
                              >
                                <p>
                                  只填写可在其他项目公开的内容，需另一位审核人批准。
                                </p>
                                <input
                                  name="alias"
                                  placeholder="公开标题"
                                  required
                                />
                                <textarea
                                  name="method"
                                  placeholder="通用方法"
                                  required
                                />
                                <textarea
                                  name="limits"
                                  placeholder="适用边界"
                                  required
                                />
                                <button className="primary">提交审核</button>
                              </form>
                            )}
                          </section>
                        )}
                        {pages.length ? (
                          <React.Suspense fallback={<p>正在加载知识图谱…</p>}>
                            <WikiGraph
                              key={pid}
                              pages={pages}
                              current={doc?.id}
                              onOpen={(id) => run(() => page(id))}
                            />
                          </React.Suspense>
                        ) : (
                          <section>
                            还没有 Wiki 页面。完成任务并审核首份 Wiki
                            提案后，页面就会出现在这里。
                          </section>
                        )}
                      </div>
                    )}
                    {[2, 7].includes(tab) && (
                      <SkillHub
                        key={pid + tab}
                        data={data}
                        c={{
                          catalog: tab === 7,
                          error: E,
                          submit: detail.submit,
                          candidate: detail.skillId,
                          api,
                          run,
                          busy,
                          base,
                          refresh,
                          authorized,
                          marketId: detail.marketId,
                          marketVersion: detail.marketVersion,
                        }}
                      >
                        {!!data.market?.bindings?.length && (
                          <section>
                            <h2>关联技能空间</h2>
                            {data.market.bindings
                              .filter((b: Row) => b.active)
                              .map((b: Row) => (
                                <a
                                  className="row"
                                  key={b.skill_id}
                                  href={"/?tab=space&skill=" + b.skill_id}
                                >
                                  {skills.find(
                                    (x: Row) =>
                                      x.candidate_id === b.candidate_id,
                                  )?.title || "技能"}{" "}
                                  · v{b.number}
                                  <small>查看 Skill Wiki 和 Raw →</small>
                                </a>
                              ))}
                          </section>
                        )}
                        <SkillLibrary
                          key={pid}
                          initialId={detail.skillId}
                          controls={
                            authorized && !workshop
                              ? { busy, run, api, base, refresh }
                              : undefined
                          }
                          skills={skills}
                          candidates={candidates.map((r: Row) => ({
                            ...r,
                            submission: data.market?.submissions.find(
                              (x: Row) => x.candidate_id === r.id,
                            )?.state,
                            marketVersion: data.market?.bindings.find(
                              (x: Row) => x.candidate_id === r.id,
                            )?.number,
                          }))}
                          pages={pages}
                          open={(id) =>
                            run(async () => {
                              go(1);
                              await page(id);
                            })
                          }
                        />
                      </SkillHub>
                    )}
                    {tab === 3 &&
                      (!tr ? (
                        <section>{taskList(tasks)}</section>
                      ) : (
                        <>
                          <section>
                            <button onClick={() => go(3)}>← 所有任务</button>
                            {taskDesktop ? (
                              <TaskSummary detail={detail} label={label} />
                            ) : (
                              <>
                            <h2>
                              {tr.title}
                              <em>{label(detail.task_status || tr.verification)}</em>
                            </h2>
                            <p>
                              最终验收 · {label(tr.acceptance?.status || "unverified")}
                              {"　"}知识沉淀 · {label(tr.status)}
                            </p>
                              </>
                            )}
                            {!!tr.acceptance?.missing?.length && (
                              <p>缺少必测项 · {tr.acceptance.missing.join("、")}</p>
                            )}
                            <p>{tr.description}</p>
                            <Markdown>{tr.summary}</Markdown>
                            {taskDesktop && detail.proposals.length > 0 && <h3 id="task-wiki" tabIndex={-1}>知识修订与审核</h3>}
                            {detail.proposals.map((p: Row) => (
                              <div key={p.id}>
                                <h3>Wiki 修订 · {label(p.status)}</h3>
                                {detail.knowledge?.revisions
                                  .filter((rev: Row) => rev.proposal_id === p.id)
                                  .map((rev: Row) => (
                                    <button
                                      key={rev.page_id}
                                      onClick={() => openTaskPage(rev.page_id)}
                                    >
                                      查看当前 Wiki · {rev.page_id}
                                      {rev.revision != null && `（写入时 v${rev.revision}）`}
                                    </button>
                                  ))}
                                <Diff value={p.preview.diff} />
                                {p.result?.review_note && (
                                  <p>审核意见 · {p.result.review_note}</p>
                                )}
                                {p.status === "preview" &&
                                  authorized &&
                                  !workshop && (
                                    <div className="flex gap-2">
                                      {[true, false].map((approve) => (
                                        <button
                                          key={String(approve)}
                                          className={approve ? "primary" : ""}
                                          onClick={() =>
                                            run(() =>
                                              mutate(
                                                "/tasks/" +
                                                  tr.task_id +
                                                  "/digest/" +
                                                  p.id +
                                                  "/decision",
                                                { approve, confirmed_by: user },
                                              ),
                                            )
                                          }
                                        >
                                          {approve ? "批准修订" : "退回"}
                                        </button>
                                      ))}
                                    </div>
                                  )}
                              </div>
                            ))}
                            {!workshop &&
                              authorized &&
                              reviews
                                .find((r: Row) => r.task_id === tr.task_id)
                                ?.candidates.filter(
                                  (r: Row) =>
                                    ["proposed", "reviewing"].includes(
                                      r.status,
                                    ) &&
                                    !data.market?.submissions.some(
                                      (s: Row) => s.candidate_id === r.id,
                                    ),
                                )
                                .map((r: Row) => (
                                  <div key={r.id}>
                                    <h3>
                                      候选技能 ·{" "}
                                      {
                                        candidates.find(
                                          (x: Row) => x.id === r.id,
                                        )?.title
                                      }
                                    </h3>
                                    <button
                                      className="primary"
                                      onClick={() => {
                                        go(2);
                                        F({ skillId: r.id });
                                      }}
                                    >
                                      {r.status === "reviewing"
                                        ? "查看报告并审批"
                                        : "选择评估程序"}
                                    </button>
                                  </div>
                                ))}
                          </section>
                          {!workshop && (
                            <TaskSkills
                              skills={detail.skills}
                              openPage={openTaskPage}
                              openRelease={(release) => {
                                go(7);
                                F({ marketId: release.skill_id, marketVersion: release.version_id });
                              }}
                            />
                          )}
                          <section>
                            <h2 id="task-events" tabIndex={-1}>执行时间线</h2>
                            <p>
                              历史测试 · {label(tr.historical_verification || tr.verification)}
                              {detail.runs && `　共 ${detail.runs.length} 个执行批次`}
                            </p>
                            {detail.runs?.map((run: Row) => (
                              <details key={run.run_id ?? ""}>
                                <summary>
                                  {run.run_id || "未标记批次"} · {run.event_indexes.length} 条记录
                                  {" · "}{run.tests} 次测试，{run.failures} 次失败
                                </summary>
                                <small>
                                  时间线序号 · {run.event_indexes.map((i: number) => i + 1).join("、")}
                                </small>
                              </details>
                            ))}
                            <EventFilter key={tr.task_id} desktop={taskDesktop} events={tr.events} runs={detail.runs}>
                              {(r, i) => (
                              <div key={i} className="row">
                                <div className="min-w-0">
                                  {i + 1} · {r.phase} {r.kind}{taskDesktop && r.check ? " · " + r.check : ""}
                                  <small>{r.run_id} · {r.raw_id}</small>
                                  {authorized && (
                                    <TaskEvidence
                                      key={r.raw_id}
                                      path={
                                        base +
                                        "/tasks/" +
                                        tr.task_id +
                                        "/events/" +
                                        r.raw_id
                                      }
                                    />
                                  )}
                                </div>
                                {r.exit_code != null && (
                                  <em>{r.exit_code === 0 ? "通过" : "失败"}</em>
                                )}
                              </div>
                              )}
                            </EventFilter>
                            <Details name="检索、技能和证据" data={tr} />
                          </section>
                        </>
                      ))}
                    {tab === 4 && (
                      <>
                        <References
                          data={data}
                          c={{
                            api,
                            run,
                            busy,
                            base,
                            refresh: workshop ? refresh : reloadDesk,
                            authorized,
                          }}
                        />
                        <section>
                          <h2>查找其他项目的经验</h2>
                          <form
                            onSubmit={submit((v) =>
                              mutate("/query", {
                                ...v,
                                shared_mode: "include",
                                record: true,
                              }),
                            )}
                          >
                            <input
                              required
                              name="query"
                              placeholder="输入要解决的问题"
                            />
                            <button className="primary">检索已发布经验</button>
                          </form>
                          {list(reuse, (r) => (
                            <details key={r.id}>
                              <summary>
                                {r.alias || r.asset_id} · v{r.version} ·{" "}
                                {label(r.action)}
                              </summary>
                              <p>{r.method}</p>
                              <p>{r.limits}</p>
                              {r.action === "found" &&
                                r.state === "published" && (
                                  <form
                                    onSubmit={submit((v) =>
                                      mutate("/reuse/" + r.id, {
                                        ...v,
                                        scenario: Number(v.scenario || 0),
                                        action: "cite",
                                      }),
                                    )}
                                  >
                                    {r.scenarios?.length > 0 && (
                                      <select name="scenario">
                                        {r.scenarios.map(
                                          (s: Row, i: number) => (
                                            <option key={i} value={i + 1}>
                                              {s.condition} · {s.instruction} ·{" "}
                                              {s.check}
                                            </option>
                                          ),
                                        )}
                                      </select>
                                    )}
                                    <input
                                      name="note"
                                      placeholder="本项目适用依据"
                                      required
                                    />
                                    <button>确认引用</button>
                                  </form>
                                )}
                            </details>
                          ))}
                        </section>
                        <section>
                          <h2>本项目共享申请</h2>
                          {list(shares, (r) => (
                            <details key={r.digest}>
                              <summary>
                                {JSON.parse(r.public_json).alias} ·{" "}
                                {label(r.state)}
                              </summary>
                              <pre>
                                {JSON.stringify(
                                  JSON.parse(r.public_json),
                                  null,
                                  2,
                                )}
                              </pre>
                              {authorized &&
                                r.applicant !== user &&
                                r.state === "pending" && (
                                  <form
                                    onSubmit={submit((v) =>
                                      mutate(
                                        "/shares/" +
                                          r.asset_id +
                                          "/" +
                                          r.version +
                                          "/decision",
                                        { ...v, digest: r.digest },
                                      ),
                                    )}
                                  >
                                    <select name="action">
                                      <option value="reject">退回</option>
                                      <option value="approve">批准公开</option>
                                    </select>
                                    <input
                                      name="reason"
                                      placeholder="审核意见"
                                      required
                                    />
                                    <button>提交决定</button>
                                  </form>
                                )}
                            </details>
                          ))}
                        </section>
                      </>
                    )}
                    {tab === 5 && (workshop || currentRole!=="member") && (
                      <>
                        {!workshop && access.role && (
                          <Learning
                            key={pid}
                            base={base}
                            api={api}
                            owner={access.role === "owner"}
                          />
                        )}
                        {authorized && !workshop && data.reviewOptions && (
                          <ReviewSettings
                            key={pid}
                            initial={data.reviewOptions}
                            available={data.dynamicAvailable}
                            controls={{ busy, run, api, base, refresh }}
                          />
                        )}
                        <section>
                          <h2>
                            当前项目 <em>{label(access.role)}</em>
                          </h2>
                          <p>{pid}</p>
                          {access.role === "owner" && (
                            <>
                              {access.members.map((m: Row) => (
                                <div className="row" key={m.username}>
                                  {m.username}
                                  <em>{label(m.role)}</em>
                                </div>
                              ))}
                              <form
                                onSubmit={submit((v) =>
                                  mutate("/sharing/members", v, "PUT"),
                                )}
                              >
                                <input
                                  name="username"
                                  placeholder="已有平台账号"
                                  required
                                />
                                <select name="role">
                                  <option value="member">成员</option>
                                  <option value="reviewer">审核人</option>
                                  <option value="remove">移除</option>
                                </select>
                                <button>更新成员权限</button>
                              </form>
                            </>
                          )}
                        </section>
                        {!workshop && (
                          <section>
                            <h2>连接 DeepSeek Harness</h2>
                            <p>
                              在 Team Project 登录窗口中使用一次性配对码，5
                              分钟内有效。
                            </p>
                            <button
                              className="primary"
                              onClick={() =>
                                run(async () =>
                                  C((await api("/auth/devices/code", {})).code),
                                )
                              }
                            >
                              生成配对码
                            </button>
                            {code && <pre>{code}</pre>}
                          </section>
                        )}
                      </>
                    )}
                  </>
                )}
              </>
            )}
          </fieldset>
          {busy && <div className="loading">正在处理…</div>}
        </article>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  sessionStorage.token ? <App /> : <Login />,
);
