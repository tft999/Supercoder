const React = require("react");
const { useState, useEffect, useRef } = React;
const name = "supercoder-knowledge";
const inject = ["slots"];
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
function Button({ sid, messageId }) {
  const [open, O] = useState(""),
    [panel, P] = useState(),
    [note, N] = useState("");
  useEffect(() => {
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
  const count = panel?.selected?.length;
  const rec =
    ((!!panel?.recommended?.length && !panel.project) ||
      (!!panel?.matches?.length && !panel.ipd)) &&
    !panel?.temporary;
  return (
    <>
      <style>
        {
          ".sc-k{display:inline-flex;gap:4px;align-items:center;color:inherit;font:inherit;font-size:12px;border:none;background:transparent;cursor:pointer;white-space:nowrap;border-radius:6px;padding:4px 7px}.sc-k:hover{background:#879ec826}.sc-k svg{width:16px;height:16px}.sc-k i{font-style:normal;color:#15836d}"
        }
      </style>
      {messageId ? (
        <>
          {panel?.sources?.length > 0 && (
            <button type="button" className="sc-k" onClick={() => O("sources")}>
              {panel.sources.some((s) => s.kind === "warning")
                ? "上下文提示"
                : "本轮上下文"}{" "}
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
            •••
          </button>
        </>
      ) : (
        <>
          {panel?.assistants && (
            <button
              type="button"
              className="sc-k"
              onClick={() => O("assistant")}
              title="智能体可选，仅作用于本次会话"
            >
              {panel.assistants.active?.name || "智能体（可选）"} ▾
            </button>
          )}
          <button
            type="button"
            className="sc-k"
            title={note || panel?.folder || "配置知识上下文"}
            onClick={() => O("pick")}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
            >
              <path d="M3 4h5v16H3zM11 4v16M15 5l4-1 3 15-4 1z" />
            </svg>
            {note
              ? "项目未连接"
              : panel
                ? [
                    panel.name || panel.folder,
                    ...(panel.ipd ? [panel.ipd.phase] : []),
                    (count || 0) + " 库",
                    (panel.skills?.length ?? "–") + " Skill",
                  ].join(" · ")
                : "项目上下文"}
            {panel?.temporary ? <i>本次</i> : rec ? <i>有推荐</i> : null}
          </button>
          {panel?.preferences && (
            <button
              type="button"
              className="sc-k"
              title="会话检索模式 · 指定文档或 Wiki"
              onClick={() => O("settings")}
            >
              {panel.preferences.pin
                ? "@ " + panel.preferences.pin.title.slice(0, 12)
                : { auto: "@ 自动", priority: "@ 优先检索", off: "检索已关" }[
                    panel.preferences.mode
                  ]}
            </button>
          )}
        </>
      )}
      {open === "assistant" && (
        <AgentPicker sid={sid} panel={panel} close={() => O("")} />
      )}
      {open && open !== "assistant" && (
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
            {h.kind === "skill" ? "Skill" : h.kind === "wiki" ? "Wiki" : "原文"}{" "}
            v{h.version}
            {h.stale ? " · 来源已更新" : ""}
          </small>
        </span>{" "}
        ↗
      </a>
      {h.item &&
        (state === "sent" ? (
          <small>已提交，可在工作台查看反馈。</small>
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
            <small>仅发送账号、资源版本和说明给维护团队。</small>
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
            {h.kind === "skill" && (
              <button type="button" onClick={() => send("used")}>
                本次已采用
              </button>
            )}
            <button type="button" onClick={() => show("report")}>
              报告问题
            </button>
          </div>
        ))}
      {error && <small role="alert">{error}</small>}
    </div>
  );
}
function AgentPicker({ sid, panel: p, close }) {
  const modal = useRef(),
    info = p?.assistants;
  const [id, pick] = useState(info?.active?.id || ""),
    [busy, wait] = useState(false),
    [error, fail] = useState("");
  useEffect(() => {
    const node = modal.current;
    node.showModal();
    return () => node.close();
  }, []);
  const item = info?.agents.find((a) => a.id === id);
  async function save(persist, followDefault = false, disable = false) {
    wait(true);
    try {
      await request(sid, "agent_pick", {
        scope: p.scope,
        project: p.project,
        agent: disable ? "" : id,
        version: disable ? 0 : item?.version || 0,
        persist,
        followDefault,
        confirmed: true,
      });
      window.dispatchEvent(new CustomEvent("sc:change", { detail: sid }));
      close();
    } catch (e) {
      fail(e.message);
      wait(false);
    }
  }
  return (
    <dialog
      ref={modal}
      onCancel={close}
      className="sc-dialog"
      aria-label="会话智能体"
    >
      <style>{style}</style>
      <header>
        <strong>会话智能体</strong>
        <button onClick={close}>×</button>
      </header>
      {info && (
        <div className="sc-content">
          <small>
            新会话默认不使用智能体。选择后从下一轮起生效，不影响其他会话。
          </small>
          {info.default && !p.followingDefault && (
            <button disabled={busy} onClick={() => save(false, true)}>
              跟随环境默认
            </button>
          )}
          {p.followingDefault && <small>本会话正在跟随环境默认。</small>}
          {p.sessionAssistant && (
            <button disabled={busy} onClick={() => save(false, false, true)}>
              本会话停用智能体
            </button>
          )}
          {info.unavailable && (
            <small>原智能体或关联资源不可用，当前会话未加载智能体。</small>
          )}
          <select
            aria-label="智能体（可选）"
            value={id}
            onChange={(e) => pick(e.target.value)}
          >
            <option value="">不使用智能体</option>
            {info.agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.recommended ? a.recommended + "推荐 · " : ""}
                {a.name} v{a.version} · {a.owner}
                {a.id === info.default ? "（默认）" : ""}
              </option>
            ))}
          </select>
          {item ? (
            <div className="sc-note">
              <b>{item.role}</b>
              <small>
                {item.owner} · v{item.version}
              </small>
              {item.dependencies.map((d) => (
                <div className="sc-row" key={d.id}>
                  <span>
                    {d.name || "无权访问"}
                    {d.version ? " v" + d.version : ""}
                  </span>
                  <small>
                    {d.kind} ·{" "}
                    {
                      {
                        ready: "可用",
                        scope: "未在当前范围",
                        manual: "需另行配置",
                        oversize: "超出上限",
                        unavailable: "不可用",
                      }[d.status]
                    }
                  </small>
                </div>
              ))}
              <small>
                角色指令会发送给当前模型，关联的 Skill 和 Prompt
                可按需读取。知识检索范围保持不变，不启动 MCP。
              </small>
              <a
                href={p.api + "/#skills/" + item.id}
                target="_blank"
                rel="noreferrer"
              >
                查看完整配置 ↗
              </a>
            </div>
          ) : (
            <small>使用现有知识范围与个人启用的 Skill。</small>
          )}
          {info.recommended
            .filter(
              (r) =>
                !info.agents.some(
                  (a) => a.id === r.id && a.version === r.version,
                ),
            )
            .map((r) => (
              <div key={r.phase} className="sc-row">
                <span>
                  {r.phase || "空间"}推荐 · {r.name} v{r.version}
                </span>
                <a
                  href={
                    p.api +
                    (r.external ? "/#market/resource/" : "/#skills/") +
                    r.id
                  }
                  target="_blank"
                  rel="noreferrer"
                >
                  查看并启用 ↗
                </a>
              </div>
            ))}
          <a href={p.api + "/#skills"} target="_blank" rel="noreferrer">
            管理我的能力 ↗
          </a>
          {error && <p role="alert">{error}</p>}
        </div>
      )}
      <footer>
        {p?.project && (id || info?.default) && (
          <button
            disabled={busy || (!!id && !item?.valid)}
            onClick={() => save(true)}
          >
            {id ? "设为当前环境默认" : "清除环境默认"}
          </button>
        )}
        <button
          className="sc-primary"
          disabled={busy || (!!id && !item?.valid)}
          onClick={() => save(false)}
        >
          {id ? "本次会话使用" : "不使用智能体"}
        </button>
      </footer>
    </dialog>
  );
}

function ResourcePicker({ sid, panel }) {
  const [q, query] = useState(""),
    [result, update] = useState(),
    [busy, wait] = useState(false);
  async function find() {
    if (busy) return;
    wait(true);
    try {
      update(
        await request(
          sid,
          q.trim() ? "resource_search" : "resource_recommend",
          { query: q.trim(), scope: panel.scope },
        ),
      );
    } catch (e) {
      update({ error: e.message });
    } finally {
      wait(false);
    }
  }
  return (
    <details className="sc-note">
      <summary style={{ cursor: "pointer" }}>查找团队资源与推荐</summary>
      <small>
        仅查询资源简介。自动推荐使用任务主题，候选简介会提供给当前模型，关闭会话检索可停止推荐。
      </small>
      <input
        type="search"
        maxLength={200}
        value={q}
        placeholder="输入任务主题，如信号边界测试"
        disabled={busy}
        onChange={(e) => {
          query(e.target.value);
          update(undefined);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.stopPropagation();
            find();
          }
        }}
      />
      <button type="button" disabled={busy} onClick={find}>
        {busy ? "查询中…" : q.trim() ? "搜索资源" : "按工作环境推荐"}
      </button>
      {result?.error && <small role="alert">{result.error}</small>}
      {result?.hits?.length === 0 && (
        <small>没有匹配项，可换个主题重试。</small>
      )}
      {result?.hits?.map((r) => (
        <div key={r.id} className="sc-book">
          <span>
            <b>{r.title}</b>
            <small>
              {r.owner} · {r.reasons.join(" · ")}
            </small>
          </span>
          <a href={r.url} target="_blank" rel="noreferrer">
            {
              {
                open: "打开知识库",
                apply: "申请引用",
                enabled: "已启用",
                review: "查看能力",
              }[r.action]
            }{" "}
            ↗
          </a>
        </div>
      ))}
    </details>
  );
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
      M(info.temporary ? "session" : "directory");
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
                    ? "本轮上下文"
                    : pick
                      ? "项目上下文"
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
                展示已加载的 Skill 和检索结果，实际采用情况以回复为准。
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
              {p.discovery && p.preferences?.mode !== "off" && (
                <ResourcePicker sid={sid} panel={p} />
              )}
              <div className="sc-note">
                <div className="sc-row">
                  <b>可用 Skill · {p.skills?.length ?? "未连接"}</b>
                  <a href={p.api + "/#skills"} target="_blank" rel="noreferrer">
                    管理 Skill ↗
                  </a>
                </div>
                {p.skills?.map((s) => (
                  <small key={s.owner + s.name}>
                    {s.name} v{s.version} · {s.owner} ·{" "}
                    {s.project ? p.name : "所有目录"}
                    {s.oversize ? " · 超出加载上限" : ""}
                  </small>
                ))}
                <small>
                  可输入 $名称 或 $名称@团队
                  指定。启用的名称、描述会提供给当前模型。 按需读取正文与附件。
                </small>
              </div>
              <div className="sc-note">
                <div className="sc-row">
                  <b>{p.name || p.folder}</b>
                  <a
                    href={p.api + "/#projects/" + p.project}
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
                {p.ipd && p.stageResources?.length > 0 && (
                  <small>
                    阶段推荐 ·{" "}
                    {p.stageResources
                      .slice(0, 3)
                      .map((r) => r.name)
                      .join("、")}
                    （共 {p.stageResources.length} 项）
                  </small>
                )}
                {!p.ipd &&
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
                {target !== p.project && (
                  <small>
                    仅变更此目录的项目关联，按项目读取 Skill
                    与知识库，清除本次临时选择。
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
                  ["directory", "当前工作目录"],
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
          inject: (sid) => ({ sid }),
        },
        Button,
      ),
    );
  }
}
