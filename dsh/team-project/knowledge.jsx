const React = require("react");
const { useState, useEffect, useRef } = React;
const name = "supercoder-knowledge";
const clientVersion = "0.8.1";
const inject = ["slots", "sessions"];
async function request(sessionId, action, data = {}) {
  const r = await fetch("/supercoder-knowledge", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Supercoder": "1" },
    body: JSON.stringify({ ...data, sessionId, action }),
  });
  const result = await r
    .json()
    .catch(() => ({ error: "请重新加载 Harness 插件" }));
  if (!r.ok || result.error) throw Error(result.error || "请检查平台连接");
  return result;
}
const style = `
.sc-tools{display:flex;flex-wrap:wrap;align-items:center;gap:3px;max-width:100%;min-width:0}
.sc-tools .sc-k{gap:4px;min-height:28px}
.sc-tools .sc-k span{max-width:9em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sc-tools .sc-k[data-rec=true]{color:#108267;background:#30ba9017}
.sc-dialog.sc-picker[open]{display:flex;flex-direction:column;max-height:min(84vh,740px)}
.sc-picker fieldset{border:none;padding:0;margin:0;display:flex;flex-direction:column;min-height:0;min-width:0}
.sc-picker section{margin:0 0 13px}
.sc-picker button.sc-choice{display:block;text-align:left;white-space:normal;width:100%;padding:10px 12px;color:#20365a;overflow-wrap:anywhere}
.sc-picker button.sc-choice[aria-pressed=true]{color:#154bb9;background:#eaf1ff}
.sc-picker button.sc-choice[aria-pressed=true]::before{content:'✓ ';font-weight:700}
.sc-picker .sc-choice small{margin-top:3px}
.sc-picker footer a{font-size:13px}
.sc-picker .sc-content{overscroll-behavior:contain}
.sc-picker .sc-group{color:#41629a;letter-spacing:.04em}
.sc-picker :focus-visible{outline:2px solid #2558cf;outline-offset:1px}

.sc-k{color:inherit;display:inline-flex;align-items:center;gap:5px;background:transparent;border:0;padding:4px 7px;cursor:pointer;font:inherit;font-size:12px;border-radius:7px;white-space:nowrap;max-width:100%}
.sc-k:hover{background:rgba(100,130,160,.14)}.sc-k svg{width:16px;height:16px}.sc-k i{font-style:normal;color:#15836d}
.sc-dialog{border:1px solid #dbe3ef;border-radius:19px;padding:0;background:#fff;color:#172940;width:min(510px,94vw);max-height:90vh;margin:auto;box-shadow:0 18px 90px #142f5430;font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif;text-align:left;white-space:normal}
.sc-dialog::backdrop{background:#13203a54;backdrop-filter:blur(2px)}
.sc-dialog *{box-sizing:border-box}.sc-dialog form{display:flex;flex-direction:column;max-height:88vh;margin:0}
.sc-dialog button,.sc-dialog input,.sc-dialog textarea,.sc-dialog select{font:inherit;color:inherit}
.sc-dialog button{display:inline-flex;align-items:center;justify-content:center;cursor:pointer;border:none;color:#2855b8;background:transparent;border-radius:9px;padding:7px 10px;white-space:nowrap}
.sc-dialog button:hover,.sc-dialog button[aria-pressed=true]{background:#e7efff}.sc-dialog button:disabled{opacity:.55;cursor:wait}
.sc-dialog .sc-primary{background:#265bdb;color:white;padding:9px 17px}.sc-dialog .sc-primary:hover{background:#1948b7}
.sc-dialog header,.sc-dialog footer,.sc-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sc-dialog header{padding:17px 22px;border-bottom:1px solid #e9edf4}.sc-dialog header strong{font-size:17px}.sc-dialog header button{font-size:20px;color:#697b95}
.sc-dialog small{display:block;color:#60748f;font-size:12px;overflow-wrap:anywhere}.sc-content{overflow:auto;min-height:0;padding:17px 22px}
.sc-dialog footer{padding:13px 22px;border-top:1px solid #e2e8f2;background:#fafbfe}
.sc-dialog input:not([type=checkbox]),.sc-dialog select,.sc-dialog textarea{display:block;border:1px solid #d4ddeb;border-radius:9px;padding:9px 11px;width:100%;margin:6px 0 12px;background:white}
.sc-dialog textarea{height:210px;resize:vertical}.sc-dialog input[type=checkbox]{width:16px;height:16px;accent-color:#265bdb;flex:none}
.sc-note{background:#f0f5ff;padding:12px;border-radius:11px;margin-bottom:13px;overflow-wrap:anywhere}
.sc-group{margin:15px 0 4px;font-size:12px;color:#5d7290;font-weight:600}
.sc-book{display:flex;align-items:center;gap:11px;border-bottom:1px solid #edf1f6;cursor:pointer;padding:10px 6px;overflow-wrap:anywhere}
.sc-book:hover{background:#f6f9ff}.sc-book span{flex:1}.sc-book em{font-size:12px;color:#167563;font-style:normal}
.sc-alert{padding:10px 22px;color:#964314;background:#fff7ed;overflow-wrap:anywhere}
.sc-dialog a{color:#2355c3}.sc-mode{display:flex;gap:3px;margin-top:14px;flex-wrap:wrap}
`;
function Button({ sid, messageId, sendAdvice, session }) {
  const [open, O] = useState(""),
    [panel, P] = useState(),
    [note, N] = useState("");
  useEffect(() => {
    O("");
    P(undefined);
    N("");
    if (messageId) {
      let live = true;
      request(sid, "sources", { messageId })
        .then((r) => {
          if (live) P(r);
        })
        .catch(() => {});
      return () => {
        live = false;
      };
    }
    let live = true,
      seq = 0;
    const load = () => {
      const n = ++seq;
      return request(sid, "panel")
        .then((p) => {
          if (live && n === seq) {
            P(p);
            N("");
          }
        })
        .catch((e) => {
          if (live && n === seq) {
            N(e.message);
            P(undefined);
          }
        });
    };
    load();
    const refresh = (e) => {
      if (e.detail === sid) load();
    };
    window.addEventListener("sc:change", refresh);
    window.addEventListener("focus", load);
    return () => {
      live = false;
      window.removeEventListener("sc:change", refresh);
      window.removeEventListener("focus", load);
    };
  }, [sid, messageId]);

  return (
    <>
      <style>{style}</style>
      {messageId ? (
        <>
          {panel?.sources?.length > 0 && (
            <button type="button" className="sc-k" onClick={() => O("sources")}>
              {panel.sources.some((s) => s.kind === "warning")
                ? "上下文提示"
                : "本轮依据"}{" "}
              · {panel.sources.length}
            </button>
          )}
          <button
            type="button"
            className="sc-k"
            aria-label="保存或投稿"
            title="保存或投稿"
            onClick={() => O("menu")}
          >
            沉淀
          </button>
        </>
      ) : panel ? (
        <Toolbar key={sid} sid={sid} p={panel} open={O} sendAdvice={sendAdvice} running={session?.running} />
      ) : (
        <button className="sc-k" title={note} onClick={() => O("pick")}>
          {note ? "连接 Supercoder" : "加载工作配置…"}
        </button>
      )}
      {pickerTitles[open] && panel && (
        <Picker
          key={[sid, open, panel.scope, panel.project, panel.assistants?.active?.id].join(
            "/",
          )}
          sid={sid}
          p={panel}
          view={open}
          change={O}
          close={() => O("")}
        />
      )}
      {open && !pickerTitles[open] && (
        <Panel
          key={sid + open}
          sid={sid}
          action={open}
          change={O}
          messageId={messageId}
          close={() => O("")}
        />
      )}
    </>
  );
}

function Signal({ h, sid, messageId }) {
  const [text, set] = useState(""),
    [state, show] = useState(""),
    [error, fail] = useState("");
  if (h.kind === "warning") return <p className="sc-note">{h.title}</p>;
  async function send(category) {
    fail("");
    show("sending");
    try {
      await request(sid, "feedback", {
        item: h.item,
        version: h.version,
        messageId,
        category,
        note: category === "error" ? text : "",
        confirmed: true,
      });
      show("sent");
    } catch (e) {
      fail(e.message);
      show("");
    }
  }
  return (
    <div>
      <a href={h.url} className="sc-book" target="_blank" rel="noreferrer">
        <span>
          {h.title}
          <small>
            {h.via} · {h.book} ·{" "}
            {h.kind === "wiki" ? "Wiki" : "原文"}{" "}
            v{h.version}
            {h.stale ? " · 来源已更新" : ""}
          </small>
        </span>{" "}
        ↗
      </a>
      {h.item &&
        (state === "sent" ? (
          <small>已记录本轮反馈。</small>
        ) : state === "sending" ? (
          <small>发送中…</small>
        ) : state === "report" ? (
          <>
            <textarea
              style={{ height: 76 }}
              maxLength={600}
              placeholder="说明问题，不要粘贴敏感信息"
              value={text}
              onChange={(e) => set(e.target.value)}
            />
            <small>发送账号、资源版本、回复标识和说明给维护团队。</small>
            <button type="button" onClick={() => show("")}>
              取消
            </button>
            <button
              type="button"
              disabled={!text.trim()}
              onClick={() => send("error")}
            >
              提交问题
            </button>
          </>
        ) : (
          <div className="sc-row">
            <button type="button" onClick={() => send("helpful")}>
              有帮助
            </button>

            <button type="button" onClick={() => show("report")}>
              报告问题
            </button>
          </div>
        ))}
      {error && <small role="alert">{error}</small>}

    </div>
  );
}
const pickerTitles = {
  work: "选择当前工作",
  assistant: "选择智能体",
  books: "知识库",

  suggest: "会话推荐",
};

const advicePrompt = "请调用综合资源推荐子智能体，结合当前空间、项目阶段和最近的任务，从本空间和资源市场推荐最多三项可复用资源。列出来源、用途和查看链接，不自动启用。";
function Toolbar({ p, open, sid, sendAdvice, running }) {
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState("");
  const locked = useRef(false);
  const off = p.preferences.mode === "off";
  async function recommend() {
    if (off || running || locked.current) return;
    locked.current = true;
    setSending(true);
    setFailure("");
    try {
      await sendAdvice();
      // Admission can precede the next session snapshot.
      await new Promise(resolve => setTimeout(resolve, 1200));
    } catch (error) {
      setFailure(error.message || "发送失败，请重试");
    } finally {
      locked.current = false;
      setSending(false);
    }
  }
  const agent = p.assistants?.active;
  const title = [p.spaceName, p.ipd?.name || p.name || p.folder]
    .filter(Boolean)
    .join(" / ");

  return (
    <div className="sc-tools">
      <button
        className="sc-k"
        type="button"
        aria-label="当前工作"
        title={title}
        onClick={() => open("work")}
      >
        <span>{p.ipd?.name || p.name || "选择工作"}</span>
        {p.ipd && <i>{p.ipd.phase}</i>} ▾
      </button>
      {p.assistants && (
        <button
          className="sc-k"
          type="button"
          aria-label="选择智能体"
          title={agent?.role || "选择会话智能体"}
          onClick={() => open("assistant")}
        >
          <span>{agent?.name || "通用助手"}</span> ▾
        </button>
      )}
      <button
        type="button"
        className="sc-k"
        title={p.preferences.pin?.title || "调整知识范围或指定资料"}
        onClick={() => open("books")}
      >
        知识库 {p.preferences.mode === "off" ? "已关" : p.selected.length}
        {p.preferences.pin ? " · 已指定" : ""} ▾
      </button>

      <button
        type="button"
        className="sc-k"
        data-rec="true"
        disabled={off || running || sending}
        title={off ? "请在知识库设置中开启检索" : running ? "请等待当前回复完成" : "发送推荐请求，在当前会话中查看结果"}
        onClick={recommend}
      >
        {sending ? "发送中…" : "智能推荐"}
      </button>
      {failure && <span role="alert" title={failure}>发送失败，请重试</span>}
      <button type="button" className="sc-k" aria-label="查看最近推荐" title="查看最近推荐"
        onClick={() => { window.dispatchEvent(new CustomEvent("sc:change",{detail:sid})); open("suggest"); }}
      >
        ▾
      </button>
    </div>
  );
}
function Picker({ sid, p, view, change, close }) {
  const modal = useRef();
  const [q, search] = useState(""),
    [busy, wait] = useState(false),
    [error, fail] = useState("");
  const [books, setBooks] = useState(p.selected);
  const info = p.assistants,
    active = info?.active;

  const match = (...args) =>
    args.join(" ").toLowerCase().includes(q.trim().toLowerCase());
  const toggle = (list, id) =>
    list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
  useEffect(() => {
    const el = modal.current;
    el.showModal();
    return () => el.close();
  }, []);
  async function act(action, fields) {
    if (busy) return;
    wait(true);
    fail("");
    try {
      await request(sid, action, {
        scope: p.scope,
        project: p.project,
        confirmed: true,
        ...fields,
      });
      window.dispatchEvent(new CustomEvent("sc:change", { detail: sid }));
      close();
    } catch (e) {
      fail(e.message);
      wait(false);
    }
  }
  const agent = (a, persist = false, followDefault = false) =>
    act("agent_pick", {
      agent: a?.id || "",
      version: a?.version || 0,
      persist,
      followDefault,
    });
  const applyBooks = (ids) => act("apply", { mode: "session", ids });

  const groups = new Map();
  function add(group, key, node) {
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(<React.Fragment key={key}>{node}</React.Fragment>);
  }
  if (view === "work") {
    const dir = p.projects.find((x) => x.id === p.directoryProject);
    if (!q)
      add(
        "默认工作",
        "dir",
        <button
          className="sc-choice"
          aria-pressed={!p.environmentOverride}
          onClick={() => act("environment_pick", { target: "" })}
        >
          跟随目录 · {dir?.name || "未绑定"}
          <small>{p.folder}</small>
        </button>,
      );
    for (const e of p.projects) {
      if (!match(e.name, e.space, e.project)) continue;
      add(
        e.space || "个人工作",
        e.id,
        <button
          className="sc-choice"
          aria-pressed={p.project === e.id && p.environmentOverride}
          onClick={() => act("environment_pick", { target: e.id })}
        >
          {e.project || e.name}
          <small>
            {e.project ? e.name + " · " : ""}
            {e.active ? "网页当前选择" : "仅切换本会话"}
          </small>
        </button>,
      );
    }
  }
  if (view === "assistant" && info) {
    if (match("通用助手"))
      add(
        "通用",
        "none",
        <button
          className="sc-choice"
          aria-pressed={!active && !p.followingDefault}
          onClick={() => agent()}
        >
          通用助手<small>保留知识范围与个人技能，不加载专属角色。</small>
        </button>,
      );
    if (info.default && !q)
      add(
        "通用",
        "follow",
        <button
          className="sc-choice"
          aria-pressed={!!p.followingDefault}
          onClick={() => agent(null, false, true)}
        >
          跟随工作默认助手
        </button>,
      );
    for (const a of info.agents) {
      if (!match(a.name, a.role, a.owner, a.description)) continue;
      add(
        a.recommended ? a.recommended + "推荐" : a.owner,
        a.id,
        <div>
          <button
            className="sc-choice"
            disabled={!a.valid}
            aria-pressed={active?.id === a.id}
            onClick={() => agent(a)}
          >
            {a.name} · v{a.version}
            {!a.valid ? " · 依赖不可用" : ""}
            <small>{a.description || a.role}</small>
            {a.dependencies?.length > 0 && (
              <small>
                {a.dependencies
                  .map(
                    (d) =>
                      (d.name || "无权访问") +
                      ({
                        ready: "",
                        manual: "（需配置）",
                        scope: "（范围外）",
                        oversize: "（超限）",
                      }[d.status] ?? "（不可用）"),
                  )
                  .join("、")}
              </small>
            )}
          </button>
          {active?.id === a.id && (
            <a
              href={p.api + "/#skills/" + a.id}
              target="_blank"
              rel="noreferrer"
            >
              查看当前助手配置 ↗
            </a>
          )}
        </div>,
      );
    }
  }
  if (view === "books") {
    for (const b of p.books) {
      if (!match(b.name, b.owner, b.description)) continue;
      add(
        b.personal ? "个人空间" : b.owner,
        b.id,
        <label className="sc-book">
          <input
            type="checkbox"
            disabled={!p.enabled}
            checked={books.includes(b.id)}
            onChange={() => setBooks(toggle(books, b.id))}
          />
          <span>
            {b.name}
            <small>
              {b.docs} 篇文档 · {b.wiki} 个 Wiki 主题
              {b.cloud ? " · 云端检索" : ""}
            </small>
          </span>
        </label>,
      );
    }
  }

  return (
    <dialog
      ref={modal}
      className="sc-dialog sc-picker"
      aria-label={pickerTitles[view]}
      onCancel={close}
      onKeyDown={(e) => e.stopPropagation()}
    >
      <style>{style}</style>
      <header>
        <div>
          <strong>{pickerTitles[view]}</strong>
          <small>
            {[p.spaceName, p.ipd?.name || p.name || p.folder, p.ipd?.phase]
              .filter(Boolean)
              .join(" / ")}
          </small>
        </div>
        <button aria-label="关闭" onClick={close}>
          ×
        </button>
      </header>
      {error && (
        <div role="alert" className="sc-alert">
          {error}
        </div>
      )}
      <fieldset disabled={busy}>
        <div className="sc-content">
          {view !== "suggest" && (
            <input
              type="search"
              aria-label="筛选"
              value={q}
              placeholder={
                "搜索" +
                {
                  work: "空间或项目",
                  assistant: "智能体和用途",
                  books: "知识库或空间",

                }[view]
              }
              onChange={(e) => search(e.target.value)}
            />
          )}
          <small>
            {
              {
                work: "选择已关联的项目或个人配置。切换会清除本会话助手、临时选库与指定技能，保留聊天记录。",
                assistant:
                  "点击即用于当前会话。切换角色会清除已指定的下一轮技能，知识库范围不变。",
                books: !p.enabled
                  ? "当前工作已关闭知识检索。"
                  : p.preferences.mode === "off"
                    ? "检索已关闭，请先在检索设置中开启。"
                    : "只影响本会话。更换范围将清除指定资料，云端库可能发送查询或资料。",

                suggest:
                  "综合资源推荐助手会结合当前空间和项目阶段，搜索资源市场。只推荐，不自动启用。",
              }[view]
            }
          </small>
          {[...groups].map(([label, rows]) => (
            <section key={label}>
              <div className="sc-group">{label}</div>
              {rows}
            </section>
          ))}
          {view === "suggest" && <Advice p={p} />}
          {view !== "suggest" && !groups.size && (
            <p className="sc-note">
              {q
                ? "没有匹配项"

                    : "暂无可用内容"}
            </p>
          )}

        </div>
        <footer>
          {view === "work" && (
            <>
              <button onClick={() => change("pick")}>目录绑定与高级设置</button>
              <a
                href={p.api + "/#environments/" + p.project}
                target="_blank"
                rel="noreferrer"
              >
                管理工作配置 ↗
              </a>
            </>
          )}
          {view === "assistant" && info && (
            <>
              <a href={p.api + "/#skills"} target="_blank" rel="noreferrer">
                管理我的能力 ↗
              </a>
              {p.project && active?.valid && active.id !== info.default && (
                <button onClick={() => agent(active, true)}>
                  设为此工作默认
                </button>
              )}
              {info?.default && (
                <button onClick={() => agent(null, true)}>清除默认</button>
              )}
            </>
          )}
          {view === "books" && (
            <>
              <button onClick={() => change("settings")}>
                检索模式与指定资料
              </button>
              {p.temporary && (
                <button onClick={() => act("apply", { mode: "reset" })}>
                  恢复默认
                </button>
              )}
              <button
                className="sc-primary"
                disabled={!p.enabled || p.preferences.mode === "off"}
                onClick={() => applyBooks(books)}
              >
                应用到本会话 · {books.length}
              </button>
            </>
          )}

          {view === "suggest" && (
            <a href={p.api + "/#market"} target="_blank" rel="noreferrer">
              浏览资源市场 ↗
            </a>
          )}
          {busy && <small role="status">正在应用…</small>}
        </footer>
      </fieldset>
    </dialog>
  );
}

function Advice({p}) {
  const advice = p.advice;
  if (p.preferences.mode === "off") return <p>本会话已关闭检索，请先在知识库设置中开启。</p>;
  return <>
    {advice && <>
      <div className="sc-group">{advice.delegated ? "子智能体推荐" : "搜索结果"} · {advice.query}</div>
      {advice.hits.map((r,i) => <div key={i} className="sc-note">
        <div className="sc-row"><b>{r.title}</b>
          <a href={r.url} target="_blank" rel="noreferrer">
            {({apply:"申请引用",review:"查看并确认",enabled:"已启用",open:"打开"})[r.action] || "查看"} ↗
          </a>
        </div>
        <small>{[r.origin,r.owner,r.version && "v"+r.version].filter(Boolean).join(" · ")}</small>
        <div>{r.reason || r.description}</div>
      </div>)}
      {!advice.hits.length && <p>未找到适合当前任务的资源。</p>}
      {advice.notice && <small>{advice.notice}</small>}
    </>}
    {!advice && <p>点击输入框下方的「智能推荐」，结果会直接发到当前会话。</p>}
  </>;
}
function Panel({ sid, action, messageId, close, change }) {
  const ref = useRef(),
    [p, P] = useState(),
    [pin, setPin] = useState(null),
    [target, chooseProject] = useState(""),
    [entries, setEntries] = useState([]),
    [ids, I] = useState([]),
    [mode, M] = useState("directory"),
    [q, Q] = useState(""),
    [busy, B] = useState(false),
    [err, E] = useState(""),
    [saved, S] = useState(),
    [title, T] = useState(""),
    [body, W] = useState(""),
    [dest, D] = useState("");
  const settings = action === "settings",
    pick = action === "pick",
    publish = action === "publish";
  const load = async () => {
    E("");
    B(true);
    try {
      if (action === "menu") return;
      if (action === "sources") {
        P(await request(sid, "sources", { messageId }));
        return;
      }
      const info = await request(sid, "panel");
      if (settings) {
        P(info);
        M(info.preferences.mode);
        setPin(info.preferences.pin);
        const catalog = await request(sid, "catalog");
        setEntries(
          catalog.entries.map((e) => ({ ...e, scope: catalog.scope })),
        );
        return;
      }
      if (!pick) {
        const draft = await request(sid, "draft", { messageId });
        W(publish ? draft.body.replace(/^# .+\n+/, "") : draft.body);
        if (publish) {
          const choices = info.books.filter(
            (b) => b.writable && info.selected.includes(b.id),
          );
          if (choices.length === 1) D(choices[0].id);
        }
        T(
          draft.body
            .split("\n")
            .find((x) => x.trim())
            ?.replace(/^[#*\s]+/, "")
            .replace(/[\\/:*?"<>|]/g, "")
            .slice(0, 50) || "工作记录",
        );
      }
      P(info);
      chooseProject(info.project);
      I(info.selected);
      M(info.temporary || info.environmentOverride ? "session" : "directory");
    } catch (e) {
      E(e.message);
    } finally {
      B(false);
    }
  };
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    load();
    return () => dialog.close();
  }, []);
  const groups = new Map();
  for (const b of p?.books || []) {
    if (
      ![b.name, b.owner, b.description]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase())
    )
      continue;
    const key = p.recommended.includes(b.id)
      ? "团队推荐"
      : b.personal
        ? "个人空间"
        : b.owner;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(b);
  }
  async function submit(which, match) {
    E("");
    B(true);
    try {
      const result = await request(
        sid,
        pick ? "apply" : settings ? "preferences" : action,
        {
          pin,
          confirmed: true,
          scope: p.scope,
          project: p.project,
          target,
          mode: which,
          team: match?.team,
          project_id: match?.ipd?.project_id,
          revision: match?.ipd?.revision,
          ids,
          library: dest,
          title,
          body,
        },
      );
      if (pick || settings) {
        window.dispatchEvent(new CustomEvent("sc:change", { detail: sid }));
        close();
      } else S(result);
    } catch (e) {
      E(e.message);
    } finally {
      B(false);
    }
  }
  const book = p?.books?.find((b) => b.id === dest);
  return (
    <dialog
      className="sc-dialog"
      ref={ref}
      onCancel={close}
      aria-label="Supercoder"
    >
      <style>{style}</style>
      <form
        onKeyDown={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (!busy && p && !saved && !p.sources)
            submit(
              pick && target !== p.project
                ? target
                  ? "bind"
                  : "unbind"
                : mode,
            );
        }}
      >
        <header>
          <div>
            <strong>
              {action === "menu"
                ? "处理这条回复"
                : settings
                  ? "本会话检索"
                  : action === "sources"
                    ? "本轮依据"
                    : pick
                      ? "目录绑定与高级设置"
                      : publish
                        ? "沉淀为知识"
                        : "保存工作成果"}
            </strong>
            <small>
              {p && !p.sources ? p.account + "　/　" + p.folder : "Supercoder"}
            </small>
          </div>
          <button type="button" aria-label="关闭" onClick={close}>
            ×
          </button>
        </header>
        {err && (
          <div role="alert" className="sc-alert">
            {err}
          </div>
        )}
        <div className="sc-content">
          {pick && (
            <small className="sc-note">
              插件 v{clientVersion} ·{" "}
              {p?.api
                ? "已连接 " +
                  p.api +
                  " · " +
                  (p.harnessApi ? "接口 v" + p.harnessApi : "请更新平台服务")
                : err
                  ? "未连接"
                  : "正在连接…"}
            </small>
          )}
          {action === "menu" ? (
            <div className="sc-row">
              <button type="button" onClick={() => change("save")}>
                保存个人成果
              </button>
              <button
                type="button"
                className="sc-primary"
                onClick={() => change("publish")}
              >
                沉淀为知识
              </button>
            </div>
          ) : p?.sources ? (
            <>
              <small>
                展示本轮检索结果，实际引用以回复为准。
              </small>
              {p.sources.map((h) => (
                <Signal
                  key={h.item || h.title}
                  h={h}
                  sid={sid}
                  messageId={messageId}
                />
              ))}
              {!p.sources.length && <p>本轮没有加载记录。</p>}
            </>
          ) : saved ? (
            <div className="sc-note">
              {saved.message}　
              <a href={saved.url} target="_blank" rel="noreferrer">
                在平台查看 ↗
              </a>
            </div>
          ) : !p ? (
            busy ? (
              "正在读取…"
            ) : (
              <div className="sc-row">
                <button
                  type="button"
                  onClick={() =>
                    request(sid, "login")
                      .then((r) => E(r.message))
                      .catch((e) => E(e.message))
                  }
                >
                  打开本机登录
                </button>
                <button type="button" onClick={load}>
                  刷新
                </button>
              </div>
            )
          ) : settings ? (
            <>
              <div className="sc-row">
                {[
                  ["auto", "自动"],
                  ["priority", "优先检索"],
                  ["off", "关闭检索"],
                ].map(([v, t]) => (
                  <button
                    key={v}
                    type="button"
                    aria-pressed={mode === v}
                    onClick={() => {
                      M(v);
                      if (v === "off") setPin(null);
                    }}
                  >
                    {t}
                  </button>
                ))}
              </div>
              <div className="sc-note" style={{ marginTop: 12 }}>
                {mode === "off"
                  ? "停止新检索。已有会话记录仍保留。"
                  : mode === "auto"
                    ? "按任务匹配资料。指定后每轮优先读取该资料的最新版本，Agent 可在选库范围内补查。"
                    : "每轮先匹配资料。缺少依据时提示 Agent 继续检索。"}
                <small>
                  仅本会话有效，服务重启后恢复自动。命中片段会进入会话并发送给当前模型。
                </small>
              </div>
              {mode !== "off" && (
                <>
                  {pin && (
                    <div className="sc-row">
                      <b>@ {pin.title}</b>
                      <button type="button" onClick={() => setPin(null)}>
                        取消指定
                      </button>
                    </div>
                  )}
                  <input
                    type="search"
                    placeholder="指定资料 · 搜索文档或 Wiki 标题"
                    value={q}
                    onChange={(e) => Q(e.target.value)}
                  />
                  {busy ? (
                    <small>读取目录中…</small>
                  ) : !entries.length ? (
                    <small>当前范围没有可用资料，请先选择知识库。</small>
                  ) : !entries.some((e) =>
                      e.title.toLowerCase().includes(q.toLowerCase()),
                    ) ? (
                    <small>没有匹配的标题</small>
                  ) : (
                    entries
                      .filter((e) =>
                        e.title.toLowerCase().includes(q.toLowerCase()),
                      )
                      .map((e) => (
                        <label className="sc-book" key={e.item}>
                          <input
                            type="checkbox"
                            checked={pin?.item === e.item}
                            onChange={() =>
                              setPin(pin?.item === e.item ? null : e)
                            }
                          />
                          <span>
                            {e.title}
                            <small>
                              {e.book} · {e.kind === "wiki" ? "Wiki" : "文档"} v
                              {e.version}
                            </small>
                          </span>
                        </label>
                      ))
                  )}
                </>
              )}
            </>
          ) : pick ? (
            <>
              {p.harnessApi >= 2 && (
                <Usage key={p.account} sid={sid} account={p.account} />
              )}

              <div className="sc-note">
                <div className="sc-row">
                  <b>{p.name || p.folder}</b>
                  <a
                    href={p.api + "/#environments/" + p.project}
                    target="_blank"
                    rel="noreferrer"
                  >
                    我的工作环境 ↗
                  </a>
                </div>
                <small>
                  {p.repository || "本地文件夹"} ·{" "}
                  {p.temporary
                    ? "临时范围"
                    : p.environmentOverride
                      ? "会话环境"
                      : p.project
                        ? "目录配置"
                        : "尚未关联"}
                </small>
                {p.ipd && (
                  <a
                    href={
                      p.api +
                      "/#space/" +
                      p.ipd.team +
                      "/ipd" +
                      (p.ipd.project_id ? "/" + p.ipd.project_id : "")
                    }
                    target="_blank"
                    rel="noreferrer"
                  >
                    {p.ipd.name} · {p.ipd.phase}阶段 · {p.ipd.status} ↗
                  </a>
                )}

                {!p.environmentOverride &&
                  !p.ipd &&
                  p.matches?.map((g) => (
                    <div key={g.ipd.project_id || g.team}>
                      <small>
                        {g.name} · {g.ipd.phase}阶段 · 新环境采用{" "}
                        {g.libraries.length}{" "}
                        个推荐库，已有环境保留个人配置。关联后向模型提供空间名、阶段、状态和技术栈。
                      </small>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => submit("connect", g)}
                      >
                        关联此空间
                      </button>
                    </div>
                  ))}
                <div className="sc-row">
                  <select
                    aria-label="关联已有项目"
                    disabled={p.environmentOverride}
                    value={target}
                    onChange={(e) => chooseProject(e.target.value)}
                  >
                    <option value="">不关联项目</option>
                    {p.projects?.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name}
                      </option>
                    ))}
                  </select>
                </div>
                {p.environmentOverride && (
                  <small>
                    本会话使用独立环境。请在「当前工作」中切换或恢复跟随目录。
                  </small>
                )}
                {target !== p.project && (
                  <small>
                    仅变更此目录的项目关联，按项目读取知识库，清除本次临时选择。
                  </small>
                )}
                {p.recommended.length > 0 && (
                  <button
                    type="button"
                    onClick={() => I([...new Set([...ids, ...p.recommended])])}
                  >
                    选中团队推荐的 {p.recommended.length} 个库
                  </button>
                )}
              </div>
              {!p.enabled && (
                <p>此项目已关闭 Agent 检索，请在平台设置中开启。</p>
              )}
              <input
                type="search"
                placeholder="搜索知识库、空间或描述"
                value={q}
                onChange={(e) => Q(e.target.value)}
              />
              {[...groups]
                .sort(
                  ([a], [b]) =>
                    Number(b === "团队推荐") - Number(a === "团队推荐"),
                )
                .map(([key, list]) => (
                  <div key={key}>
                    <div className="sc-group">{key}</div>
                    {list.map((b) => (
                      <label key={b.id} className="sc-book">
                        <input
                          type="checkbox"
                          checked={ids.includes(b.id)}
                          disabled={!p.enabled || target !== p.project}
                          onChange={(e) =>
                            I(
                              e.target.checked
                                ? [...ids, b.id]
                                : ids.filter((i) => i !== b.id),
                            )
                          }
                        />
                        <span>
                          {b.name}
                          <small>
                            {b.owner} · {b.docs} 份资料 · {b.wiki} 个主题
                          </small>
                        </span>
                        {b.cloud && <em>云端</em>}
                      </label>
                    ))}
                  </div>
                ))}
              {!groups.size && <small>没有匹配的可用知识库</small>}
              <div className="sc-mode">
                {[
                  ...(!p.environmentOverride
                    ? [["directory", "当前工作目录"]]
                    : []),
                  ["session", "仅本次会话"],
                ].map(([v, t]) => (
                  <button
                    type="button"
                    key={v}
                    aria-pressed={mode === v}
                    onClick={() => M(v)}
                  >
                    {t}
                  </button>
                ))}
              </div>
              <small>
                {mode === "session"
                  ? "会话结束或服务重启后恢复目录配置。"
                  : p.project
                    ? "更新项目「" +
                      p.name +
                      "」的知识库，关联同一项目的目录也会生效。"
                    : "确认后自动建立项目并记住此目录。"}{" "}
                云端库可能向模型服务发送查询或资料。
              </small>
              {p.temporary && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => submit("reset")}
                >
                  恢复目录配置
                </button>
              )}
            </>
          ) : (
            <>
              <label>
                {publish ? "文档标题" : "文件名 · Markdown"}
                <input
                  required
                  maxLength={150}
                  value={title}
                  onChange={(e) => T(e.target.value)}
                />
              </label>
              {publish && (
                <label>
                  保存到
                  <select
                    required
                    value={dest}
                    onChange={(e) => D(e.target.value)}
                  >
                    <option value="">选择可投稿的文档库</option>
                    {p.books
                      .filter((b) => b.writable)
                      .map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.owner} / {b.name}
                        </option>
                      ))}
                  </select>
                </label>
              )}
              {publish && (
                <button
                  type="button"
                  onClick={() =>
                    W(
                      body.trimEnd() +
                        "\n\n## 适用场景\n\n## 操作步骤\n\n## 验证方法\n\n## 注意事项\n",
                    )
                  }
                >
                  追加经验模板
                </button>
              )}
              <label>
                正文
                <textarea
                  required
                  value={body}
                  onChange={(e) => W(e.target.value)}
                />
              </label>
              <small>
                {publish
                  ? book
                    ? (book.personal
                        ? "仅个人可见。"
                        : "提交后该库读者可以查看。") +
                      (book.cloud ? "此库已启用云端处理。" : "")
                    : "只提交框内文本，请先移除敏感信息。"
                  : "保存为个人成果，未入库前不参与检索。"}
              </small>
            </>
          )}
        </div>
        {p && !p.sources && (
          <footer>
            <small>
              {saved
                ? "操作完成"
                : pick
                  ? target !== p.project
                    ? "本次只更新目录关联"
                    : "已选 " + ids.length + " 个知识库"
                  : settings
                    ? pin
                      ? "已指定 1 份资料"
                      : "未指定资料"
                    : "仅处理本条回复"}
            </small>
            {saved ? (
              <button type="button" onClick={close}>
                完成
              </button>
            ) : (
              <button
                className="sc-primary"
                disabled={busy || (pick && !p.enabled && target === p.project)}
              >
                {busy
                  ? "处理中…"
                  : pick && target !== p.project
                    ? target
                      ? "确认关联"
                      : "解除关联"
                    : pick || settings
                      ? "确认应用"
                      : publish
                        ? "确认提交"
                        : "确认保存"}
              </button>
            )}
          </footer>
        )}
      </form>
    </dialog>
  );
}
function apply(ctx) {
  const loaded = () => request("", "loaded", { clientVersion });
  loaded().catch(() => setTimeout(() => loaded().catch(() => {}), 2000));
  for (const slot of [
    "conversation.input.left",
    "conversation.chat.assistant-actions",
  ]) {
    ctx.slots.inject(slot, () =>
      ctx.slots.register(
        {
          name: slot,
          id: "supercoder-knowledge",
          order: 17,
          inject: (sid) => ({
            sid,
            sendAdvice: async () => {
              const binding = ctx.sessions.binding(sid);
              if (!binding) throw Error("当前会话已关闭");
              const result = await binding.session.prompt([{ type: "text", text: advicePrompt }], "queue");
              if (!result.ok) throw Error(result.error.message);
            },
          }),
        },
        Button,
      ),
    );
  }
}
