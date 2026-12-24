import { useState, useEffect } from "react";
import Markdown from "react-markdown";
import { ArrowRight, FileText, BookOpen, Database, Layers } from "lucide-react";
import { Delta } from "./Workspace";
import "./spaces.css";
type R = Record<string, any>;
const date = (s: string) => s?.slice(0, 16).replace("T", " ");
const project = (id: string) => "/?project=" + encodeURIComponent(id);
const skillLink = (sid: string) =>
  "/?tab=space&skill=" + encodeURIComponent(sid);
const kinds: R = {
  agent_trace: "执行轨迹",
  test_report: "检查报告",
  task_feedback: "任务反馈",
  human_document: "原始文档",
  git_commit: "提交记录",
};

function Source({ path, api }: R) {
  const [value, show] = useState<R>(),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    api(path)
      .then((v: R) => {
        if (live) show(v);
      })
      .catch((e: Error) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [path]);
  if (!value) return <p>{error || "读取本地证据…"}</p>;
  let text = value.text;
  try {
    text = JSON.stringify(JSON.parse(text), null, 2);
  } catch {}
  return (
    <>
      <pre>{text}</pre>
      <small>
        {value.truncated ? "仅显示前 64 KB · " : ""}
        {value.digest}
      </small>
    </>
  );
}

export function ProjectRaw({
  api,
  base,
  pages,
  run,
  busy,
  user,
  tasks,
  bindings,
  catalog,
}: R) {
  const [raw, save] = useState<R[]>([]),
    [filter, find] = useState(""),
    [kind, chooseKind] = useState(""),
    [ids, pick] = useState<string[]>([]),
    [doc, edit] = useState<R>(),
    [focus, open] = useState(
      new URLSearchParams(location.search).get("raw") || "",
    ),
    [message, say] = useState("");
  async function load() {
    save(await api(base + "/raw"));
  }
  useEffect(() => {
    load().catch((e) => say(e.message));
  }, [base]);
  const selected = raw.find((x) => x.id === focus);
  const task = (x: R) => tasks.find((t: R) => t.id === x.task_id)?.title;
  const name = (x: R) =>
    x.summary === "test" || x.summary === "patch"
      ? task(x) || kinds[x.source_type]
      : x.summary || task(x) || kinds[x.source_type];
  const rows = raw.filter(
    (x) =>
      (!kind || x.source_type === kind) &&
      [name(x), task(x), x.id, x.source_version, kinds[x.source_type]]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()),
  );
  const pid = base.split("/").pop();
  const used = bindings.filter((b: R) => b.used_tasks?.length);
  const eligible = used.filter((b: R) =>
    ids.every((id) => {
      const r = raw.find((x) => x.id === id);
      return (
        r?.source_type === "human_document" && b.used_tasks.includes(r.task_id)
      );
    }),
  );
  return (
    <>
      <section>
        <details>
          <summary>补充项目 Raw · 添加原始文档</summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const v = Object.fromEntries(new FormData(form));
              run(async () => {
                const r = await api(base + "/raw", {
                  ...v,
                  actor: user,
                  via_agent: "web",
                  source_type: "human_document",
                });
                await load();
                open(r.id);
                find("");
                chooseKind("");
                pick((old) => [...old, r.id]);
                form.reset();
                say("原始文档已保存，已选作 Wiki 来源。");
              });
            }}
          >
            <select name="task_id" aria-label="来源工作任务">
              <option value="">仅归入项目</option>
              {tasks
                .filter((t: R) =>
                  used.some((b: R) => b.used_tasks.includes(t.id)),
                )
                .map((t: R) => (
                  <option key={t.id} value={t.id}>
                    {t.title} · {date(t.completed_at)}
                  </option>
                ))}
            </select>
            <input name="summary" placeholder="资料标题" required />
            <textarea
              name="content"
              placeholder="粘贴经授权的本地文字材料"
              required
            />
            <button className="primary" disabled={busy}>
              保存原始文档
            </button>
          </form>
        </details>
        {message && <p role="status">{message}</p>}
      </section>
      <div className="spaceSplit">
        <section className="rawList">
          <h2>
            证据目录 <em>{rows.length}</em>
          </h2>
          <input
            placeholder="搜索任务、资料或类型"
            value={filter}
            onChange={(e) => find(e.target.value)}
          />
          <select
            aria-label="资料类型"
            value={kind}
            onChange={(e) => chooseKind(e.target.value)}
          >
            <option value="">全部资料</option>
            {Object.entries(kinds).map(([k, label]) => (
              <option key={k} value={k}>
                {label} · {raw.filter((r) => r.source_type === k).length}
              </option>
            ))}
          </select>
          {!!ids.length && (
            <button onClick={() => pick([])}>清空已选 · {ids.length}</button>
          )}
          {rows.map((x) => (
            <div className="rawPick" key={x.id}>
              <input
                type="checkbox"
                aria-label={"选择 " + name(x)}
                checked={ids.includes(x.id)}
                onChange={(e) =>
                  pick(
                    e.target.checked
                      ? [...ids, x.id]
                      : ids.filter((id) => id !== x.id),
                  )
                }
              />
              <button
                className={focus === x.id ? "active" : ""}
                onClick={() => open(x.id)}
              >
                <small>
                  {kinds[x.source_type]} · {date(x.captured_at)}
                </small>
                {name(x)}
                {task(x) !== name(x) && <small>{task(x)}</small>}
                <small>{x.source_version || x.id}</small>
              </button>
            </div>
          ))}
        </section>
        <div>
          <section>
            {selected ? (
              <>
                <h2>
                  {name(selected)}
                  <button onClick={() => open("")}>收起</button>
                </h2>
                {selected.task_id && (
                  <a href={project(pid) + "&task=" + selected.task_id}>
                    回到来源任务 →
                  </a>
                )}
                {pages
                  .filter((p: R) => p.source_refs?.includes(focus))
                  .map((p: R) => (
                    <a
                      className="row"
                      key={p.id}
                      href={project(pid) + "&tab=wiki&page=" + p.id}
                    >
                      关联 Wiki · {p.title}
                    </a>
                  ))}
                <Source key={focus} path={base + "/raw/" + focus} api={api} />
              </>
            ) : (
              <p>
                打开一份资料查看原文。勾选多份资料后可合并到同一 Wiki 主题。
              </p>
            )}
          </section>
          <section>
            <h2>
              整理到项目 Wiki <em>已选 {ids.length} 份</em>
            </h2>
            <select
              aria-label="整理到项目 Wiki"
              disabled={busy}
              value={doc?.id || ""}
              onChange={(e) => {
                const key = e.target.value;
                if (!key) edit(undefined);
                else
                  run(async () => edit(await api(base + "/wiki/pages/" + key)));
              }}
            >
              <option value="">创建新主题</option>
              {pages
                .filter(
                  (p: R) =>
                    ["draft", "reviewed"].includes(p.status) &&
                    ["team", "project"].includes(p.access),
                )
                .map((p: R) => (
                  <option key={p.id} value={p.id}>
                    {p.title} · r{p.revision}
                  </option>
                ))}
            </select>
            <form
              key={doc?.id || "new"}
              onSubmit={(e) => {
                e.preventDefault();
                const v = Object.fromEntries(new FormData(e.currentTarget));
                run(async () => {
                  const source_refs = [
                    ...new Set([...(doc?.source_refs || []), ...ids]),
                  ];
                  const r = await api(
                    base + "/wiki/pages" + (doc ? "/" + doc.id : ""),
                    {
                      ...v,
                      source_refs,
                      actor: user,
                      status: "draft",
                      ...(doc
                        ? { base_revision: doc.revision }
                        : { kind: "experience", owner: user }),
                    },
                    doc ? "PUT" : "POST",
                  );
                  location.assign(project(pid) + "&tab=wiki&page=" + r.id);
                });
              }}
            >
              <input
                name="title"
                defaultValue={doc?.title}
                required
                placeholder="Wiki 主题"
              />
              <textarea
                name="body"
                rows={6}
                defaultValue={doc?.body}
                required
                placeholder="记录结论、适用条件和例外，保留证据关联"
              />
              <button className="primary" disabled={!ids.length || busy}>
                {doc ? "保留原证据并提交新修订" : "创建有证据的草稿"}
              </button>
            </form>
          </section>
          {!!used.length && (
            <section>
              <details>
                <summary>关联到 Skill Raw · 仅限项目原始文档</summary>
                <p>
                  只可补充同一任务有实际检查回执的版本。文档保留在来源项目，供手工引用，不自动发给模型。
                </p>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const v = Object.fromEntries(new FormData(e.currentTarget));
                    run(async () => {
                      const result = await api(base + "/skill-examples", {
                        ...v,
                        raw_ids: ids,
                      });
                      location.assign(
                        skillLink(result.skill_id) + "&view=Skill%20Raw",
                      );
                    });
                  }}
                >
                  <select name="version_id" aria-label="关联技能版本" required>
                    <option value="">
                      {eligible.length
                        ? "选择技能与版本"
                        : "所选材料没有共同的技能使用记录"}
                    </option>
                    {eligible.map((b: R) => (
                      <option key={b.version_id} value={b.version_id}>
                        {catalog.find((s: R) => s.id === b.skill_id)?.title} · v
                        {b.number}
                      </option>
                    ))}
                  </select>
                  <select name="category" aria-label="经验分类">
                    <option>案例</option>
                    <option>反例</option>
                    <option>适用边界</option>
                  </select>
                  <button className="primary" disabled={busy || !ids.length}>
                    关联所选原始文档
                  </button>
                </form>
              </details>
            </section>
          )}
        </div>
      </div>
    </>
  );
}

export function SkillSpace({ desk, api, run, busy, reload }: R) {
  const params = new URLSearchParams(location.search);
  const id = params.get("skill");
  const s = desk?.catalog.find((x: R) => x.id === id);
  const [query, search] = useState(""),
    [page, set] = useState(params.get("view") || "概览"),
    [data, save] = useState<R>(),
    [error, fail] = useState("");
  const path = "/skills/" + id;
  async function load() {
    save(await api(path + "/space"));
  }
  useEffect(() => {
    if (id) load().catch((e) => fail(e.message));
  }, [id]);
  if (!desk) return <p>读取技能目录…</p>;
  if (!s)
    return (
      <>
        <div className="heading">
          <h1>技能空间</h1>
          <input
            className="spaceSearch"
            placeholder="查找技能"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </div>
        <div className="spaceCards">
          {desk.catalog
            .filter((x: R) =>
              x.title.toLowerCase().includes(query.toLowerCase()),
            )
            .map((x: R) => (
              <a key={x.id} href={skillLink(x.id)}>
                <div className="heading">
                  <Layers />
                  <em>v{x.versions[0].number}</em>
                </div>
                <h2>{x.title}</h2>
                <p>{x.wiki[0].body}</p>
                <div className="row">
                  <small>
                    {x.projects} 个关联项目 · {x.versions.length} 个版本
                  </small>
                  <ArrowRight />
                </div>
              </a>
            ))}
        </div>
        {!desk.catalog.length && (
          <section>
            技能经审核发布后会在这里积累版本、验证和工作反馈。未发布的候选保留在项目技能中。
          </section>
        )}
      </>
    );
  if (!data) return <p>{error || "读取技能知识…"}</p>;
  const v = s.versions[0],
    approved = data.notes.filter((x: R) => x.state === "approved");
  const tabs = [
    "概览",
    "SKILL.md",
    "Skill Wiki",
    "Skill Raw",
    "演化历史",
    "使用项目",
  ];
  const projects = new Map<string, R>();
  for (const ver of s.versions)
    for (const a of ver.activity)
      if (!projects.has(a.project_id)) projects.set(a.project_id, a);
  function go(key: string) {
    set(key);
    history.replaceState(
      {},
      "",
      skillLink(s.id) + "&view=" + encodeURIComponent(key),
    );
  }
  async function refresh() {
    await load();
    await reload();
  }
  return (
    <>
      <a href="/?tab=space">← 全部技能</a>
      <div className="heading">
        <h1>{s.title}</h1>
        <em>v{v.number}</em>
      </div>
      <div className="spaceTabs">
        {tabs.map((t) => (
          <button
            key={t}
            onClick={() => go(t)}
            className={page === t ? "active" : ""}
          >
            {t}
          </button>
        ))}
      </div>
      {page === "概览" && (
        <>
          <div className="deskStats">
            {[
              [FileText, "执行版本", s.versions.length, "演化历史"],
              [
                BookOpen,
                "Wiki 主题",
                1 + new Set(approved.map((n: R) => n.topic)).size,
                "Skill Wiki",
              ],
              [Database, "可见证据", data.raw.length, "Skill Raw"],
            ].map(([Icon, label, n, t]: any) => (
              <button key={t} onClick={() => go(t)}>
                <Icon />
                <span>
                  {label}
                  <b>{n}</b>
                </span>
                <ArrowRight />
              </button>
            ))}
          </div>
          <section>
            <h2>适用范围</h2>
            <div className="md">
              <Markdown>{s.wiki[0].body}</Markdown>
            </div>
          </section>
          <Journal s={s} />
        </>
      )}
      {page === "SKILL.md" && (
        <section>
          <h2>当前发布正文 · v{v.number}</h2>
          <pre>{v.body}</pre>
        </section>
      )}
      {page === "Skill Wiki" && (
        <Topics {...{ s, data, refresh, run, busy, api, go }} />
      )}
      {page === "Skill Raw" && (
        <section>
          <h2>证据库 · {data.raw.length}</h2>
          {data.discovery?.length>0 && <details open>
            <summary>检索与采用 · 按可见任务去重</summary>
            {data.discovery.map((d:R)=><p key={d.number}>v{d.number}　命中 {d.hits}　读取 {d.reads}　采用 {d.uses}　跳过 {d.skips}</p>)}
            <small>同一任务可重新选择。只有实际检查进入下方证据库。</small>
          </details>}
          <p>
            仅显示你有权查看的实际使用记录与同任务的补充材料。独立验证见演化历史。
          </p>
          {!data.raw.length && <p>暂无可见的使用记录。</p>}
          {data.raw.map((r: R) => (
            <details key={r.id}>
              <summary>
                v{r.number} ·{" "}
                {r.category || (r.exit_code === 0 ? "通过" : "失败")} · {r.name}{" "}
                · {r.title} · {date(r.created_at)}
              </summary>
              <a href={project(r.project_id) + "&tab=raw&raw=" + r.raw_id}>
                查阅项目原始证据 →
              </a>
            </details>
          ))}
        </section>
      )}
      {page === "演化历史" && (
        <>
          <Journal s={s} />
          <section>
            <h2>独立发布验证</h2>
            {data.validations?.map((r: R) => (
              <details key={r.number}>
                <summary>v{r.number} · 验证用例</summary>
                {Object.entries(r.checks).map(([key, checks]: any) =>
                  checks.length ? (
                    <div key={key}>
                      <h3>{key}</h3>
                      {checks.map((x: R, i: number) => (
                        <div className="row" key={i}>
                          {x.case}
                          <small>
                            基线 {x.baseline ? "通过" : "失败"} → 候选{" "}
                            {x.candidate ? "通过" : "失败"}
                          </small>
                        </div>
                      ))}
                    </div>
                  ) : null,
                )}
              </details>
            ))}
          </section>
          <section>
            <h2>正文变更</h2>
            {s.versions.map((x: R, i: number) => (
              <details key={x.id}>
                <summary>
                  v{x.number} · {x.project} · {date(x.published_at)}
                </summary>
                {s.versions[i + 1] && (
                  <Delta before={s.versions[i + 1].body} after={x.body} />
                )}
                <pre>{x.body}</pre>
              </details>
            ))}
          </section>
        </>
      )}
      {page === "使用项目" && (
        <section>
          <h2>历史关联项目 · {s.projects}</h2>
          <p>仅列出你有权访问的项目。</p>
          {[...projects.values()].map((a) => (
            <a
              key={a.project_id}
              className="row"
              href={project(a.project_id) + "&tab=skills"}
            >
              {a.name || a.project}
              <ArrowRight />
            </a>
          ))}
        </section>
      )}
    </>
  );
}

function Journal({ s }: R) {
  return (
    <section>
      <h2>验证与工作观察</h2>
      <p>随新版本和工作检查自动更新。检查次数与独立任务数分开统计。</p>
      {s.versions.map((v: R) => (
        <div key={v.id} className="row">
          <span>
            v{v.number} · 固定用例通过 {v.report.before} → {v.report.after}
            <small>{date(v.published_at)}</small>
          </span>
          <span>
            {v.feedback
              ? v.feedback.tasks +
                " 项工作 · " +
                v.feedback.passed +
                " 次通过 · " +
                v.feedback.failed +
                " 次失败"
              : "暂无工作检查"}
          </span>
        </div>
      ))}
    </section>
  );
}

function Topics({ s, data, api, run, busy, refresh, go }: R) {
  const [draft, edit] = useState<R>(),
    [msg, say] = useState("");
  const history = data.notes.filter((n: R) => n.state === "approved");
  const latest = history.filter(
    (n: R, i: number) => history.findIndex((x: R) => x.topic === n.topic) === i,
  );
  const label = (r: R) =>
    "v" +
    r.number +
    " · " +
    (r.raw_id
      ? r.name +
        " / " +
        r.title +
        (" · " + (r.category || (r.exit_code ? "失败" : "通过")))
      : "独立验证");
  function sources(n: R) {
    return (
      <div className="evidenceLinks">
        {data.raw
          .filter((r: R) => n.evidence.includes(r.id))
          .map((r: R) =>
            r.raw_id ? (
              <a
                key={r.id}
                href={project(r.project_id) + "&tab=raw&raw=" + r.raw_id}
              >
                {n.automatic && n.citations?.[r.id] + " · "}
                {label(r)}
              </a>
            ) : (
              <button key={r.id} onClick={() => go("Skill Raw")}>
                {label(r)}
              </button>
            ),
          )}
        {!!n.restricted && (
          <small>另有 {n.restricted} 份受项目权限保护的证据</small>
        )}
      </div>
    );
  }
  const start = (n?: R) => {
    edit({
      topic: n?.topic || "",
      body: n?.body || "",
      base_revision: n?.revision || 0,
      evidence: n?.evidence || [],
      version_id: s.versions[0].id,
    });
    say("");
  };
  return (
    <>
      <div className="heading">
        <h2>知识主题</h2>
        {data.can_write && data.raw.length > 0 && (
          <button className="primary" onClick={() => start()}>
            新建主题
          </button>
        )}
      </div>
      <section>
        <h2>自主维护</h2>
        <p>
          智能体仅根据已授权项目的实际技能检查归纳经验。草稿由管理员审核，通过后参与后续技能提案。可在来源项目的「项目设置」启用。
        </p>
      </section>
      {msg && <section role="status">{msg}</section>}
      {draft && (
        <section>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await api("/skills/" + s.id + "/notes", {
                  ...draft,
                  confirmed: true,
                });
                edit(undefined);
                say("已提交给独立管理员审核，当前执行版本保持不变。");
                await refresh();
              });
            }}
          >
            <input
              placeholder="主题，如适用边界、常见反例"
              required
              maxLength={100}
              readOnly={!!draft.base_revision}
              value={draft.topic}
              onChange={(e) => edit({ ...draft, topic: e.target.value })}
            />
            <textarea
              required
              maxLength={6000}
              rows={7}
              placeholder="记录可跨项目复用的经验，去除客户、文件路径等敏感信息"
              value={draft.body}
              onChange={(e) => edit({ ...draft, body: e.target.value })}
            />
            <fieldset className="reviewOptions">
              <legend>引用 Skill Raw · 至少一份</legend>
              {data.raw.map((r: R) => (
                <label key={r.id}>
                  <input
                    type="checkbox"
                    checked={draft.evidence.includes(r.id)}
                    onChange={(e) =>
                      edit({
                        ...draft,
                        evidence: e.target.checked
                          ? [...draft.evidence, r.id]
                          : draft.evidence.filter((k: string) => k !== r.id),
                      })
                    }
                  />
                  {label(r)} · {date(r.created_at)}
                </label>
              ))}
            </fieldset>
            <label className="shareCheck">
              <input type="checkbox" required />{" "}
              我已脱敏，允许团队查阅主题和正文，并用于后续技能提案。原始证据仍按来源权限访问。
            </label>
            <div className="deskFilters">
              <button
                className="primary"
                disabled={busy || !draft.evidence.length}
              >
                提交审核
              </button>
              <button type="button" onClick={() => edit(undefined)}>
                取消
              </button>
            </div>
          </form>
        </section>
      )}
      {data.notes
        .filter((n: R) => n.state !== "approved")
        .map((n: R) => (
          <section key={n.id}>
            <h2>
              {n.topic}
              <em>{n.state === "pending" ? "待审核" : "已退回"}</em>
            </h2>
            <small>
              v{n.number} · {n.author} · {date(n.created_at)}
            </small>
            <pre>{n.body}</pre>
            {n.automatic && (
              <div className="deskFilters">
                {n.checks.map((x: R) => (
                  <em key={x.ref}>
                    {x.ref} · v{x.number} · {x.passed ? "通过" : "失败"}
                  </em>
                ))}
              </div>
            )}
            {sources(n)}
            {n.reason && <p>{n.reason}</p>}
            {n.can_review && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const approve =
                    (e.nativeEvent as SubmitEvent).submitter?.getAttribute(
                      "value",
                    ) === "approve";
                  const reason = String(
                    new FormData(e.currentTarget).get("reason"),
                  );
                  run(async () => {
                    await api("/admin/skills/" + s.id + "/notes/" + n.id, {
                      approve,
                      reason,
                    });
                    await refresh();
                    say(approve ? "已发布到 Skill Wiki。" : "已退回。");
                  });
                }}
              >
                <Delta
                  before={
                    latest.find((x: R) => x.topic === n.topic)?.body || ""
                  }
                  after={n.body}
                />
                <input name="reason" placeholder="审核意见，退回时必填" />
                <div className="deskFilters">
                  <button disabled={busy} value="approve" className="primary">
                    审核通过并公开
                  </button>
                  <button disabled={busy} value="reject">
                    退回
                  </button>
                </div>
              </form>
            )}
          </section>
        ))}
      {latest.map((n: R) => (
        <section key={n.id}>
          <h2>
            {n.topic}
            {n.automatic && " · 智能体归纳"}
            <em>
              r{n.revision} · v{n.number}
            </em>
          </h2>
          <div className="md">
            <Markdown>{n.body}</Markdown>
          </div>
          {sources(n)}
          {data.can_write && !n.automatic && (
            <button onClick={() => start(n)}>修订主题</button>
          )}
          <details>
            <summary>修订与来源 · {n.revision}</summary>
            {history
              .filter((x: R) => x.topic === n.topic)
              .map((x: R) => (
                <div key={x.id}>
                  <h3>
                    r{x.revision} · {date(x.decided_at)}
                  </h3>
                  <pre>{x.body}</pre>
                  {sources(x)}
                </div>
              ))}
          </details>
        </section>
      ))}
      <section>
        <h2>
          技能说明与适用边界 <em>r{s.wiki[0].revision}</em>
        </h2>
        <div className="md">
          <Markdown>{s.wiki[0].body}</Markdown>
        </div>
        <details>
          <summary>说明修订历史</summary>
          {s.wiki.map((w: R) => (
            <p key={w.revision}>
              r{w.revision} · {w.body}
            </p>
          ))}
        </details>
      </section>
      <Journal s={s} />
    </>
  );
}
