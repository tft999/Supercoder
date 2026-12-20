import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import Markdown from "react-markdown";
import { ReactFlow, Background, Controls } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Layers,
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

type Row = Record<string, any>;
const workshop = location.port === "8031",
  params = new URLSearchParams(location.search);
const nav = [
  "工作台",
  "项目 Wiki",
  "技能库",
  "任务记录",
  "跨项目复用",
  "项目设置",
];
const icons = [LayoutDashboard, BookOpen, Blocks, ListChecks, Share2, Settings];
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
};
const label = (s: string) => states[s] || s;
async function api(path: string, body?: Row, method = body ? "POST" : "GET") {
  const r = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + (sessionStorage.token || ""),
    },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && sessionStorage.token) {
      sessionStorage.clear();
      location.reload();
    }
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : data.detail?.[0]?.msg || "请求失败 " + r.status,
    );
  }
  return data;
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
  const [user, U] = useState(""),
    [projects, P] = useState<Row[]>([]),
    [pid, I] = useState(""),
    [tab, T] = useState(params.has("task") ? 3 : 0),
    [query, Q] = useState(""),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const [data, D] = useState<Row>({}),
    [detail, F] = useState<Row>({}),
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
    ].includes(r.state),
  );
  const todo = workshop ? Number(!!lab?.current?.preview) : reviews.length;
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
    U(who.username);
    const p = await api("/projects");
    P(p);
    I(
      p.find((x: Row) => x.id === (id || params.get("project")))?.id ||
        p[0]?.id ||
        "",
    );
  }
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
    ]);
    if (lab && lab.project_id !== pid && !params.has("project")) {
      await init(lab.project_id);
      return;
    }
    D({
      tasks,
      pages,
      skills: skill.active,
      impact: skill.impact,
      activity,
      queue,
      access,
      reuse,
      shares,
      lab,
      candidates,
    });
  }
  useEffect(() => {
    run(() => init());
  }, []);
  useEffect(() => {
    if (pid)
      run(async () => {
        await refresh();
        const tid = params.get("task");
        if (tid && pid === params.get("project")) await task(tid);
      });
  }, [pid]);
  useEffect(() => {
    if (!pid || busy || !data.access) return;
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
  }, [pid, data, busy]);
  function go(n: number) {
    T(n);
    F({});
    H("");
    M("正文");
    Q("");
    E("");
    params.delete("task");
    history.replaceState({}, "", pid ? "/?project=" + pid : "/");
  }
  async function task(id: string) {
    const [trace, proposals] = await Promise.all([
      get("/tasks/" + id + "/trace"),
      get("/tasks/" + id + "/digest"),
    ]);
    go(3);
    F({ trace, proposals });
    history.replaceState({}, "", "/?project=" + pid + "&task=" + id);
  }
  async function page(id: string, raw = "") {
    const path = "/wiki/pages/" + id;
    const [doc, evo, graph] = await Promise.all([
      get(path),
      get(path + "/evolution?raw_id=" + raw),
      get("/pages/" + id + "/neighbors"),
    ]);
    F({ doc, evo, graph });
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
            {r.owner} · {r.created_at}
          </small>
        </span>
        <em>{label(r.status)}</em>
      </button>
    ));
  const pagesList = (rows: Row[]) =>
    list(rows, (r) => (
      <button
        key={r.id}
        className="row"
        onClick={() =>
          run(async () => {
            go(1);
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
        {nav.map((name, i) => {
          const Icon = icons[i];
          return (
            <button
              key={i}
              className={tab === i ? "active" : ""}
              onClick={() => go(i)}
            >
              <Icon />
              {name}
            </button>
          );
        })}
        <footer>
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
          <select
            aria-label="切换项目"
            disabled={busy}
            value={pid}
            onChange={(e) => {
              go(0);
              D({});
              I(e.target.value);
              history.replaceState({}, "", "/?project=" + e.target.value);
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
          {search}
          <button title="待审核" onClick={() => go(0)}>
            <Bell />
            {todo || ""}
          </button>
        </header>
        <article>
          {error && (
            <div className="error" role="alert">
              {error}
              <button onClick={() => run(pid ? refresh : () => init())}>
                重新加载
              </button>
            </div>
          )}
          <fieldset disabled={busy}>
            {(form || (!pid && user && !workshop)) && (
              <section>
                <h2>{form || "创建第一个项目"}</h2>
                <form
                  onSubmit={submit(async (v) => {
                    if (form === "新建任务") {
                      await mutate("/tasks", { ...v, owner: user });
                      go(3);
                    } else {
                      const p = await api("/projects", { ...v, owner: user });
                      go(0);
                      D({});
                      await init(p.project.id);
                      history.replaceState({}, "", "/?project=" + p.project.id);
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
            {pid && data.access && (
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
                    {tab === 0 && (
                      <>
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
                        <div className="columns">
                          <div>
                            <section>
                              <h2>
                                最近任务{" "}
                                <button onClick={() => go(3)}>
                                  全部 <ArrowRight />
                                </button>
                              </h2>
                              {tasks.length ? (
                                taskList(tasks.slice(0, 5))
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
                            {!workshop && (
                              <section>
                                <h2>
                                  待我审核 <em>{todo}</em>
                                </h2>
                                {reviews.length ? (
                                  reviews.map((r: Row) => (
                                    <button
                                      className="row"
                                      key={r.task_id}
                                      onClick={() => run(() => task(r.task_id))}
                                    >
                                      <span>
                                        {
                                          tasks.find(
                                            (t: Row) => t.id === r.task_id,
                                          )?.title
                                        }
                                        <small>
                                          {r.state === "wiki_review"
                                            ? "Wiki 修订"
                                            : "技能验证"}
                                        </small>
                                      </span>
                                      <ArrowRight />
                                    </button>
                                  ))
                                ) : (
                                  <p>目前没有需要你处理的事项。</p>
                                )}
                              </section>
                            )}
                            <section>
                              <h2>项目知识</h2>
                              {["Wiki 页面", "生效技能", "复用记录"].map(
                                (s, i) => (
                                  <button
                                    className="row"
                                    key={s}
                                    onClick={() => go([1, 2, 4][i])}
                                  >
                                    {s}
                                    <strong>
                                      {[pages, skills, reuse][i].length}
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
                      <div className="reader">
                        <section>
                          <h2>目录</h2>
                          {pagesList(pages)}
                        </section>
                        <section>
                          {!doc ? (
                            <p>选择页面，查看正文、关联知识和修订依据。</p>
                          ) : (
                            <>
                              <h2>
                                {doc.title} <em>r{doc.revision}</em>
                              </h2>
                              <div className="flex flex-wrap gap-1">
                                {[
                                  "正文",
                                  "关系图",
                                  "修订历史",
                                  "来源证据",
                                  "申请共享",
                                ].map((s) => (
                                  <button
                                    key={s}
                                    className={s === mode ? "active" : ""}
                                    onClick={() => M(s)}
                                  >
                                    {s}
                                  </button>
                                ))}
                              </div>
                              {mode === "正文" && (
                                <div className="md">
                                  <Markdown>{doc.body}</Markdown>
                                </div>
                              )}
                              {mode === "关系图" && (
                                <div style={{ height: 380 }}>
                                  <ReactFlow
                                    fitView
                                    nodesDraggable={false}
                                    nodes={[doc, ...detail.graph.neighbors].map(
                                      (r, i) => ({
                                        id: String(i),
                                        data: { label: r.title },
                                        position: {
                                          x: i ? 260 : 0,
                                          y: i
                                            ? i * 95
                                            : detail.graph.count * 48 + 45,
                                        },
                                      }),
                                    )}
                                    edges={detail.graph.neighbors.map(
                                      (r: Row, i: number) => ({
                                        id: String(i),
                                        source: "0",
                                        target: String(i + 1),
                                        label: r.edge,
                                      }),
                                    )}
                                    onNodeClick={(_, n) => {
                                      if (+n.id)
                                        run(() =>
                                          page(
                                            detail.graph.neighbors[+n.id - 1]
                                              .page_id,
                                          ),
                                        );
                                    }}
                                  >
                                    <Background />
                                    <Controls />
                                  </ReactFlow>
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
                                      <small>
                                        {r.cited ? "已引用" : "关联"}
                                      </small>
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
                            </>
                          )}
                        </section>
                      </div>
                    )}
                    {tab === 2 && (
                      <>
                        <section>
                          <h2>当前生效</h2>
                          {skillList(skills)}
                        </section>
                        <section>
                          <h2>版本与验证</h2>
                          {list(
                            candidates.filter((r: Row) => r.trial),
                            (r) => (
                              <details key={r.id}>
                                <summary>
                                  {r.title} · {label(r.status)}{" "}
                                  {r.trial.report?.after != null &&
                                    " · " +
                                      r.trial.report.before +
                                      " → " +
                                      r.trial.report.after +
                                      " 项通过"}
                                </summary>
                                <Markdown>{r.body}</Markdown>
                                <Details data={r.trial} name="验证记录" />
                              </details>
                            ),
                          )}
                        </section>
                      </>
                    )}
                    {tab === 3 &&
                      (!tr ? (
                        <section>{taskList(tasks)}</section>
                      ) : (
                        <>
                          <section>
                            <button onClick={() => go(3)}>← 所有任务</button>
                            <h2>
                              {tr.title}
                              <em>{label(tr.verification)}</em>
                            </h2>
                            <p>{tr.description}</p>
                            <Markdown>{tr.summary}</Markdown>
                            {detail.proposals.map((p: Row) => (
                              <div key={p.id}>
                                <h3>Wiki 修订 · {label(p.status)}</h3>
                                <Diff value={p.preview.diff} />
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
                                ?.candidates.slice(-1)
                                .map((r: Row) => (
                                  <div key={r.id}>
                                    <h3>候选技能</h3>
                                    <Markdown>
                                      {
                                        candidates.find(
                                          (v: Row) => v.id === r.id,
                                        )?.body
                                      }
                                    </Markdown>
                                    {detail.preview ? (
                                      <>
                                        <pre>
                                          {JSON.stringify(
                                            detail.preview,
                                            null,
                                            2,
                                          )}
                                        </pre>
                                        <button
                                          className="primary"
                                          onClick={() =>
                                            run(() =>
                                              mutate(
                                                "/skills/" + r.id + "/validate",
                                                { confirmed: true },
                                              ),
                                            )
                                          }
                                        >
                                          确认验证并按结果发布
                                        </button>
                                      </>
                                    ) : (
                                      <button
                                        onClick={() =>
                                          run(async () =>
                                            F({
                                              ...detail,
                                              preview: (
                                                await api(
                                                  base +
                                                    "/skills/" +
                                                    r.id +
                                                    "/validate",
                                                  { confirmed: false },
                                                )
                                              ).preview,
                                            }),
                                          )
                                        }
                                      >
                                        查看验证范围
                                      </button>
                                    )}
                                  </div>
                                ))}
                          </section>
                          <section>
                            <h2>执行时间线</h2>
                            {list(tr.events, (r, i) => (
                              <div key={i} className="row">
                                <span>
                                  {i + 1} · {r.phase} {r.kind}
                                  <small>{r.raw_id}</small>
                                </span>
                                {r.exit_code != null && (
                                  <em>{r.exit_code === 0 ? "通过" : "失败"}</em>
                                )}
                              </div>
                            ))}
                            <Details name="检索、技能和证据" data={tr} />
                          </section>
                        </>
                      ))}
                    {tab === 4 && (
                      <>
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
                    {tab === 5 && (
                      <>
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
