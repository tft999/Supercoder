import { SkillImprovements } from "./SkillImprovements";
import { SkillDatasets } from "./SkillDatasets";
import { useSheet } from "./DeskFeedback";
import { SpaceAssistants, Reference } from "./Assistants";
import { blank, ConfigEditor, ConfigPreview, types } from "./Capabilities";
import { useDesktopSpace } from "./SpaceDesktop";
import { SkillGovernance } from "./SkillGovernance";
import { SkillAssessment } from "./SkillAssessment";
import { Feedback } from "./Quality";
import { useEffect, useState } from "react";
import {
  Plus,
  Upload,
  Download,
  Search,
  X,
  FileCode2,
  History,
  ChevronRight,
  Check,
  ShieldCheck,
  PackageOpen,
} from "lucide-react";
import { api, type Row } from "./deskApi";
import "./teamSkills.css";
import { Bundle, Changes, readPackage, type Files } from "./SkillFiles";

const feedbackLabels: Row = {
  used: "确认采用",
  helpful: "有帮助",
  error: "错误",
  missing: "缺口",
  suggest: "建议",
};
const labels: Row = {
  pending: "待审核",
  draft: "草稿",
  rejected: "已退回",
  idle: "已发布",
};
const events: Row = {
  assign: "调整维护人",
  discard: "放弃修订",
  submit: "提交审核",
  withdraw: "撤回审核",
  edit: "修改草稿",
  create: "创建草稿",
  publish: "审核发布",
  reject: "退回",
  restore: "恢复历史版本",
  list: "市场审核通过",
  request_market: "申请上架",
  removed: "管理员下架",
  blocked: "紧急禁用",
  unlocked: "解除禁用",
  unlist: "从市场下架",
  retire: "停止团队发布",
};
const template =
  "---\nname: \ndescription: \n---\n\n## 使用场景\n\n## 操作步骤\n\n## 验证方法\n";
function file(content: string, filename: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([content], { type: "text/markdown;charset=utf-8" }),
  );
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
function Source({ text, title }: { text: string; title: string }) {
  return (
    <section className="sg-source">
      <div className="line">
        <b>{title}</b>
        <button
          type="button"
          onClick={() =>
            file(text, text.startsWith("{") ? "config.json" : "SKILL.md")
          }
        >
          <Download />
          导出
        </button>
      </div>
      <pre>{text}</pre>
    </section>
  );
}
type Props = {
  space?: Row;
  market?: boolean;
  query?: string;
  initialId?: string;
  pendingOnly?: boolean;
  focusVersion?: number;
  spaces?: Row[];
  assistants?: boolean;
  refresh: () => void;
};
export function CapabilityDetail({
  space,
  market,
  detail: d,
  focusVersion,
  spaces,
  close,
  refresh,
}: Props & { detail: Row; close: () => void }) {
  const modal = useSheet();
  const desktop = useDesktopSpace();
  const kind = d.kind || "skill",
    skill = kind === "skill",
    filename = skill ? "SKILL.md" : kind + ".json",
    initial = d.draft || d.content || (skill ? template : blank(kind));
  const [edit, write] = useState(!d.id),
    [content, set] = useState(initial),
    [project, scope] = useState(d.project || ""),
    [maintainer, assign] = useState(d.maintainer || ""),
    [summary, summarize] = useState(d.summary || ""),
    [release, describe] = useState(d.summary || ""),
    [files, attach] = useState<Files>(
      (d.draft ? d.draft_files : d.files) || {},
    ),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [note, reason] = useState(""),
    [links, setLinks] = useState<Row[]>(d.proposals || []),
    [tab, choose] = useState(
      desktop && space && d.can_govern && d.version && location.hash.endsWith("/improve-"+d.id) ? "improve" : focusVersion
        ? "history"
        : d.draft
          ? "draft"
          : d.version
            ? "live"
            : "history",
    );
  useEffect(() => {
    if (focusVersion && tab === "history")
      modal.current
        ?.querySelector(".sg-version[open]")
        ?.scrollIntoView({ block: "start" });
  }, [focusVersion, tab, modal]);
  const pinned =
    !skill &&
    d.enabled &&
    d.enabled !== d.version &&
    d.versions?.find((v: Row) => v.version === d.enabled);
  const oversized =
    skill &&
    Array.from(d.content || "").length +
      Array.from(Object.values(d.files || {}).join("")).length >
      16000;
  const server = kind === "agent" && d.runtime === "wiki";
  const lead = space?.role === "lead",
    pending = d.state === "pending";
  async function send(action: string, version = d.version) {
    const messages: Row = {
      discard: "放弃本次修订及附件？当前发布版不会改变。",
      retire:
        "停止发布会同时从市场下架，并清除所有人的平台启用记录。无法收回已导出的文件。",
      unlist: "下架后，团队外的启用记录将清除。空间成员仍可使用团队发布版。",
      list:
        "确认将团队 v" +
        d.version +
        " 的正文和附件提交市场审核？通过后向全部登录用户公开，外部用户需要重新启用被替换的版本。",
      restore:
        "将 v" + version + " 恢复为一个新的团队版本。市场版及已启用版本不变。",
      publish: "确认发布给空间内所有成员？不会同时上架资源市场。",
    };
    if (messages[action] && !confirm(messages[action])) return;
    wait(true);
    fail("");
    try {
      if (action === "cancel-market")
        await api("/market/review/" + d.review.id, { action: "withdraw" });
      else if (action === "save" || action === "send")
        await api(
          d.id ? "/skills/" + d.id + "/draft" : "/skills/create/" + space?.id,
          {
            kind,
            content,
            template_release: d.id ? undefined : d.template_release,
            summary,
            files,
            submit: action === "send",
            revision: d.revision || 0,
          },
        );
      else
        await api("/skills/" + d.id + "/action", {
          action,
          proposals: action === "publish" ? Object.fromEntries(links.map(p => [p.id,p.revision])) : undefined,
          expected_pins:
            action === "disable" && d.environment_pins?.length
              ? Object.fromEntries(
                  d.environment_pins.map((p: Row) => [p.id, p.version]),
                )
              : undefined,
          revision: d.revision,
          version,
          note: action === "publish" || action === "reject" ? note : "",
          release,
          project,
          maintainer,
        });
      refresh();
    } catch (e: any) {
      fail(e.message);
      wait(false);
    }
  }
  function dismiss() {
    if (
      !busy &&
      (!edit ||
        (content === initial &&
          summary === (d.summary || "") &&
          JSON.stringify(files) ===
            JSON.stringify((d.draft ? d.draft_files : d.files) || {})) ||
        confirm("放弃未保存的修改？"))
    )
      close();
  }
  return (
    <dialog
      className="sg-modal"
      ref={modal}
      aria-label={types[kind] + " 详情"}
      onCancel={(e) => {
        e.preventDefault();
        dismiss();
      }}
    >
      <div className="sg-head line">
        <div>
          <small>
            {space?.name || d.owner} / {types[kind]}
          </small>
          <h3>{d.name || "新建 " + types[kind]}</h3>
        </div>
        <button onClick={dismiss} aria-label="关闭">
          <X />
        </button>
      </div>
      <fieldset disabled={busy}>
        {error && <p role="alert">{error}</p>}
        {edit ? (
          <div className="sg-edit">
            {!skill ? (
              <ConfigEditor {...{ kind, content, set }} locked={!!d.id} />
            ) : (
              <>
                <div className="line">
                  <b>SKILL.md</b>
                  <label className="sg-upload">
                    <Upload />
                    导入文件
                    <input
                      type="file"
                      accept=".md,.zip"
                      onChange={async (e) => {
                        const f = e.target.files?.[0];
                        if (!f) return;
                        e.target.value = "";
                        try {
                          const pack = await readPackage(f);
                          if (
                            content === template ||
                            confirm("用导入文件替换当前编辑内容？")
                          ) {
                            set(pack.content);
                            attach(pack.files);
                            fail("");
                          }
                        } catch (e: any) {
                          fail(e.message || "无法读取文件");
                        }
                      }}
                    />
                  </label>
                </div>
                <small>
                  name 使用小写英文、数字和连字符。description
                  描述适用场景。可导入 SKILL.md 或 ZIP。附件支持
                  references、assets、templates 内的 .md 和 .txt，不支持脚本。
                </small>
                <textarea
                  aria-label="SKILL.md 正文"
                  maxLength={100000}
                  spellCheck={false}
                  value={content}
                  onChange={(e) => set(e.target.value)}
                />
                <Bundle
                  content={content}
                  files={files}
                  remove={(n) =>
                    attach(
                      Object.fromEntries(
                        Object.entries(files).filter(([k]) => k !== n),
                      ),
                    )
                  }
                />
              </>
            )}
            <label>
              变更说明
              <input
                value={summary}
                maxLength={400}
                placeholder="说明本次改动，供审核人确认"
                onChange={(e) => summarize(e.target.value)}
              />
            </label>
            <div className="sg-bar">
              <button className="outline" onClick={() => send("save")}>
                保存草稿
              </button>
              <button className="solid" onClick={() => send("send")}>
                提交审核
              </button>
            </div>
          </div>
        ) : (
          <>
            <nav>
              {[
                [d.version, "live", "团队发布版"],
                [d.draft, "draft", labels[d.state]],
                [desktop && space && d.datasets_enabled, "assessment", "评测"],
                [desktop && space && d.can_govern && d.version, "improve", "改进提案"],
                [
                  d.versions?.length || d.events?.length,
                  "history",
                  "版本与记录",
                ],
              ].map(([show, k, title]) =>
                show ? (
                  <button
                    key={k}
                    className={tab === k ? "active" : ""}
                    onClick={() => {
                      choose(k);
                      fail("");
                    }}
                  >
                    {k === "live" && !space ? "发布版" : title}
                  </button>
                ) : null,
              )}
            </nav>
            {tab === "assessment" && desktop && space && <SkillDatasets team={space.id} sid={d.id}/>}
            {tab === "improve" && <SkillImprovements detail={d} onChange={setLinks} choose={choose} edit={title=>{summarize(title);write(true)}}/>}
            {tab === "draft" && (
              <>
                <p>
                  {d.draft_author} · {labels[d.state]}　
                  {d.version ? "当前团队使用 v" + d.version : "尚未发布"}
                </p>
                {desktop && pending && d.can_govern && (
                  <SkillGovernance detail={d} draft />
                )}
                {links.length > 0 && <button className="outline" onClick={()=>choose("improve")}>关联提案 · 已核验 {links.filter(p=>p.state==="ready").length} / {links.length}</button>}
                {d.comment && (
                  <p className="sg-warning">退回意见　{d.comment}</p>
                )}
                {!skill && (
                  <ConfigPreview
                    detail={{
                      kind,
                      content: d.draft,
                      dependencies: d.draft_dependencies,
                    }}
                  />
                )}
                {d.summary && <p>提交说明　{d.summary}</p>}
                {d.content && (
                  <Changes
                    before={{ [filename]: d.content, ...d.files }}
                    after={{ [filename]: d.draft, ...d.draft_files }}
                  />
                )}
                <details open={!d.content}>
                  <summary>完整内容</summary>
                  <div className={d.content ? "sg-compare" : ""}>
                    {d.content && (
                      <Source text={d.content} title={"当前 v" + d.version} />
                    )}
                    <Source
                      text={d.draft}
                      title={pending ? "送审内容" : "草稿"}
                    />
                  </div>
                  {skill && <Bundle files={d.draft_files} content={d.draft} />}
                </details>
                {pending && lead && (
                  <>
                    <label>
                      公开版本说明
                      <input
                        value={release}
                        maxLength={400}
                        onChange={(e) => describe(e.target.value)}
                        placeholder="随版本展示给有权使用的人"
                      />
                    </label>
                    <label>
                      内部审核意见
                      <input
                        value={note}
                        maxLength={400}
                        placeholder="退回时必填"
                        onChange={(e) => reason(e.target.value)}
                      />
                    </label>
                  </>
                )}
                <div className="sg-bar">
                  {pending ? (
                    <>
                      <button onClick={() => send("withdraw")}>撤回审核</button>
                      {lead && (
                        <>
                          <button
                            className="outline"
                            disabled={!note.trim()}
                            onClick={() => send("reject")}
                          >
                            退回修改
                          </button>
                          <button
                            className="solid"
                            disabled={links.some(p=>p.state!=="ready")}
                            onClick={() => send("publish")}
                          >
                            <ShieldCheck />
                            审核发布
                          </button>
                        </>
                      )}
                    </>
                  ) : (
                    <>
                      {!!d.version && (
                        <button
                          className="sg-danger"
                          onClick={() => send("discard")}
                        >
                          放弃修订
                        </button>
                      )}
                      <button onClick={() => write(true)}>继续编辑</button>
                      <button className="solid" onClick={() => send("submit")}>
                        提交审核
                      </button>
                    </>
                  )}
                </div>
              </>
            )}
            {tab === "live" && (
              <>
                <p>
                  v{d.version}　·　{d.author}　·　{d.created}
                </p>
                {d.note && <p>版本说明　{d.note}</p>}

                {!!d.previous && (
                  <p className="sg-warning">
                    市场 v{d.previous}{" "}
                    已被替换，原选择已暂停。请核对新版后重新启用。
                    <button onClick={() => send("dismiss")}>忽略提醒</button>
                  </p>
                )}
                {!!d.enabled &&
                  d.enabled !== d.version &&
                  d.versions?.some((v: Row) => v.version === d.enabled) && (
                    <>
                      <b>与已启用 v{d.enabled} 对比</b>
                      <Changes
                        before={((v: Row) => ({
                          [filename]: v.content,
                          ...v.files,
                        }))(
                          d.versions.find((v: Row) => v.version === d.enabled),
                        )}
                        after={{ [filename]: d.content, ...d.files }}
                      />
                    </>
                  )}
                {market && spaces && <Reference spaces={spaces} item={d} />}
                {server ? (
                  <p className="sg-scope">
                    服务端 Wiki 助手 ·
                    由空间负责人在「能力资源」配置，不加载到本地会话。
                  </p>
                ) : (
                  <div className="sg-scope">
                    <label>
                      使用范围
                      <select
                        aria-label="使用范围"
                        value={project}
                        onChange={(e) => scope(e.target.value)}
                      >
                        <option value="">所有目录（含未关联目录）</option>
                        {d.projects?.map((p: Row) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <small>
                      {d.enabled
                        ? "个人设置已启用 v" +
                          d.enabled +
                          " · " +
                          d.scope_name +
                          "。"
                        : ""}
                      {skill ? (
                        <>
                          登录新版 DSH
                          后每轮按任务加载，命中内容将发送给当前模型。可输入 $
                          {d.name} 指定。
                        </>
                      ) : kind === "agent" ? (
                        "启用后可在 DSH 选择此助手。选中后允许读取关联的 Skill 与 Prompt。知识库仍受当前范围限制。"
                      ) : (
                        "仅登记与预览，不会自动执行。"
                      )}
                    </small>
                    <small>
                      环境内的固定版本和关闭项优先生效。
                      {d.environment_pins?.map((p: Row) => (
                        <a key={p.id} href={"#environments/" + p.id}>
                          {p.name} 固定 v{p.version}{" "}
                        </a>
                      ))}
                      <a href="#environments">查看工作环境</a>
                    </small>
                    {oversized && (
                      <p className="sg-warning">
                        超过 16,000 字符，本版只能导出，无法自动加载。
                      </p>
                    )}
                  </div>
                )}
                <div className="sg-bar">
                  {!server && !!d.enabled && project !== d.project && (
                    <button
                      className="solid"
                      onClick={() => send("scope", d.enabled)}
                    >
                      保存范围
                    </button>
                  )}
                  {(!!d.enabled || !!d.environment_pins?.length) && (
                    <button onClick={() => send("disable")}>
                      {d.environment_pins?.length
                        ? "全部停用并清除环境固定"
                        : "停用"}
                    </button>
                  )}
                  {!server &&
                    !d.blocked &&
                    !oversized &&
                    !d.dependencies?.some((r: Row) => r.unavailable) &&
                    d.enabled !== d.version && (
                      <button className="solid" onClick={() => send("enable")}>
                        {d.enabled ? "切换到" : "启用"} v{d.version}
                      </button>
                    )}
                  {d.editable && d.state === "idle" && (
                    <button className="outline" onClick={() => write(true)}>
                      创建修订
                    </button>
                  )}
                </div>
                {skill ? (
                  <>
                    <Source text={d.content} title={filename} />
                    <Bundle files={d.files} content={d.content} />
                  </>
                ) : (
                  <>
                    {pinned && (
                      <>
                        <h4>已启用 v{pinned.version}</h4>
                        <ConfigPreview detail={{ ...pinned, kind }} />
                        <details>
                          <summary>查看与导出已启用配置</summary>
                          <Source text={pinned.content} title={filename} />
                        </details>
                        <h4>最新发布 v{d.version} · 尚未切换</h4>
                      </>
                    )}
                    <ConfigPreview detail={d} />
                    <details>
                      <summary>查看与导出配置</summary>
                      <Source text={d.content} title={filename} />
                    </details>
                  </>
                )}
                {!d.blocked && (
                  <Feedback kind="skill" id={d.id} version={d.version} />
                )}
                {d.signals && (
                  <p className="op-signal">
                    员工确认采用{" "}
                    {d.signals.find((s: Row) => s.category === "used")?.total ||
                      0}{" "}
                    · 有帮助{" "}
                    {d.signals.find((s: Row) => s.category === "helpful")
                      ?.total || 0}
                    　<a href="#feedback">查看问题反馈 →</a>
                  </p>
                )}
                {lead && (
                  <section className="sg-distribution">
                    <div className="line">
                      <label>
                        维护人{" "}
                        <select
                          value={maintainer}
                          onChange={(e) => assign(e.target.value)}
                        >
                          {d.candidates?.map((m: Row) => (
                            <option key={m.username}>{m.username}</option>
                          ))}
                        </select>
                      </label>
                      {maintainer !== d.maintainer && (
                        <button onClick={() => send("assign")}>
                          保存维护人
                        </button>
                      )}
                    </div>
                    <p>
                      启用分布　
                      {(d.distribution || [])
                        .map(
                          (v: Row) => "v" + v.version + " · " + v.total + " 人",
                        )
                        .join("　") || "暂无启用"}
                    </p>
                    <b>分发范围</b>
                    {d.blocked && (
                      <p className="sg-warning">
                        管理员已禁用，暂停所有启用与分发。{d.review?.comment}
                      </p>
                    )}
                    {d.review?.state === "pending" && (
                      <p>
                        v{d.review.version}{" "}
                        待市场审核。发布新团队版会自动撤回本次申请。
                        <button onClick={() => send("cancel-market")}>
                          撤回申请
                        </button>
                      </p>
                    )}
                    {d.review?.state === "rejected" && (
                      <p className="sg-warning">
                        市场已退回 v{d.review.version} · {d.review.comment}
                      </p>
                    )}
                    {d.review?.state === "removed" && d.review.comment && (
                      <p>管理员下架 · {d.review.comment}</p>
                    )}
                    <p>
                      团队 v{d.version}　·　
                      {d.listed ? "企业市场 v" + d.listed : "仅本空间"}
                    </p>
                    <div className="sg-bar">
                      {!d.blocked &&
                        d.review?.state !== "pending" &&
                        d.listed !== d.version && (
                          <button
                            className="outline"
                            onClick={() => send("list")}
                          >
                            {d.listed ? "申请更新市场版本" : "申请上架"}
                          </button>
                        )}
                      {!!d.listed && (
                        <button onClick={() => send("unlist")}>市场下架</button>
                      )}
                      <button
                        className="sg-danger"
                        onClick={() => send("retire")}
                      >
                        停止团队发布
                      </button>
                    </div>
                  </section>
                )}
              </>
            )}
            {tab === "history" && (
              <>
                {desktop && space && d.can_govern && !!d.version && <SkillImprovements detail={d} onChange={setLinks} choose={choose} edit={title=>{summarize(title);write(true)}} historyOnly/>}
                {d.versions?.map((v: Row) => (
                  <details
                    className="sg-version"
                    key={v.version}
                    open={focusVersion === v.version ? true : undefined}
                  >
                    <summary>
                      v{v.version}　{v.note || "团队发布"}　
                      <small>
                        {v.publisher} · {v.created}
                      </small>
                      {desktop && v.feedback && (
                        <small className="sg-version-feedback">
                          {v.version === d.version ? "当前版本" : "历史版本"} ·{" "}
                          {Object.keys(v.feedback).length
                            ? "反馈次数 · " +
                              Object.keys(feedbackLabels)
                                .filter((key) => v.feedback[key])
                                .map(
                                  (key) =>
                                    feedbackLabels[key] + " " + v.feedback[key],
                                )
                                .join(" · ")
                            : "暂无可见反馈"}
                        </small>
                      )}
                    </summary>
                    {desktop && space && skill && v.feedback && (
                      <SkillAssessment sid={d.id} version={v} />
                    )}
                    {desktop && d.can_govern && (
                      <SkillGovernance detail={d} version={v.version} />
                    )}
                    <Source text={v.content} title={"v" + v.version} />
                    {skill && <Bundle content={v.content} files={v.files} />}
                    {lead && d.state === "idle" && v.version !== d.version && (
                      <button onClick={() => send("restore", v.version)}>
                        恢复为新版本
                      </button>
                    )}
                  </details>
                ))}
                {!!d.events?.length && (
                  <>
                    <h3>
                      <History />
                      操作记录
                    </h3>
                    {d.events.map((ev: Row, i: number) => (
                      <div className="sg-event" key={i}>
                        <b>
                          {events[ev.action]}{" "}
                          {ev.version &&
                          [
                            "restore",
                            "publish",
                            "list",
                            "unlist",
                            "retire",
                          ].includes(ev.action)
                            ? "v" + ev.version
                            : ""}
                        </b>{" "}
                        · {ev.actor}　<small>{ev.created}</small>
                        {ev.note && <p>{ev.note}</p>}
                      </div>
                    ))}
                  </>
                )}
              </>
            )}
          </>
        )}
      </fieldset>
    </dialog>
  );
}
export function TeamSkills({
  space,
  market = false,
  query = "",
  initialId,
  pendingOnly,
  assistants,
  refresh,
}: Props) {
  const [list, load] = useState<Row[]>(),
    [error, fail] = useState(""),
    [detail, open] = useState<Row>(),
    [q, search] = useState(""),
    [kind, filterKind] = useState(""),
    [tab, filter] = useState(
      pendingOnly ? "pending" : !space && !market ? "enabled" : "all",
    );
  const endpoint = "/skills?market=" + market + "&team=" + (space?.id || "");
  useEffect(() => {
    let live = true;
    api(endpoint)
      .then((r) => {
        if (live) load(r.map((i: Row) => ({ kind: "skill", ...i })));
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [endpoint]);
  useEffect(() => {
    if (initialId) void inspect(initialId);
  }, [initialId]);
  async function inspect(id: string) {
    try {
      open(await api(endpoint + "&sid=" + encodeURIComponent(id)));
    } catch (e: any) {
      fail(e.message);
    }
  }
  const personal = !space && !market;
  const tabs = space
    ? [
        ["all", "全部"],
        ["pending", "待审核"],
        ["draft", "草稿与退回"],
        ["live", "已发布"],
        ["retired", "已停发"],
      ]
    : [
        ["enabled", "已启用"],
        ["updates", "待更新"],
        ["all", "全部可用"],
      ];
  function matches(i: Row, t: string) {
    return (
      t === "all" ||
      (t === "pending" && i.state === "pending") ||
      (t === "draft" && ["draft", "rejected"].includes(i.state)) ||
      (t === "live" && i.version > 0) ||
      (t === "retired" && !i.version && i.state === "idle") ||
      (t === "enabled" && (!!i.enabled || !!i.environment_pins?.length)) ||
      (t === "updates" && (i.previous || (i.enabled && i.enabled < i.version)))
    );
  }
  const visible = list?.filter(
    (i) =>
      (!kind || kind === i.kind) &&
      matches(i, tab) &&
      [
        i.name,
        i.description,
        i.draft_description,
        i.owner,
        i.tags,
        i.phases,
        types[i.kind],
      ]
        .join(" ")
        .toLowerCase()
        .includes((market ? query : q).trim().toLowerCase()),
  );
  return (
    <div className="sg">
      {space && assistants && (
        <SpaceAssistants space={space} refresh={refresh} />
      )}
      {personal && (
        <>
          <div className="line">
            <h1>我的能力</h1>
            <a href="#market/skills">
              发现更多能力 <ChevronRight />
            </a>
          </div>
          <p>
            在 DSH 中切换工作助手，或在工作环境设置默认助手。Skill
            按需读取，升级需你确认。
          </p>
        </>
      )}
      {!market && (
        <>
          <div className="sg-tools">
            <label>
              <Search />
              <input
                type="search"
                value={q}
                onChange={(e) => search(e.target.value)}
                placeholder="搜索名称、描述或团队"
              />
            </label>
            <select
              className="cap-select"
              aria-label="能力类型"
              value={kind}
              onChange={(e) => filterKind(e.target.value)}
            >
              <option value="">全部类型</option>
              {Object.keys(types)
                .filter((k) => k !== "knowledge")
                .map((k) => (
                  <option key={k} value={k}>
                    {types[k]}
                  </option>
                ))}
            </select>
            {space && space.role !== "viewer" && (
              <details className="cap-add">
                <summary className="solid">
                  <Plus />
                  新建能力
                </summary>
                <div>
                  {Object.keys(types)
                    .filter((k) => k !== "knowledge")
                    .map((k) => (
                      <button
                        key={k}
                        onClick={(e) => {
                          e.currentTarget.closest("details")!.open = false;
                          filterKind(k);
                          filter("all");
                          search("");
                          open({ kind: k });
                        }}
                      >
                        {types[k]}
                      </button>
                    ))}
                </div>
              </details>
            )}
          </div>
          <div className="sg-tabs">
            {tabs
              .filter(
                ([key]) =>
                  personal ||
                  key === tab ||
                  key === "all" ||
                  list?.some((i) => matches(i, key)),
              )
              .map(([key, title]) => (
                <button
                  key={key}
                  aria-pressed={tab === key}
                  onClick={() => filter(key)}
                >
                  {title} {list?.filter((i) => matches(i, key)).length}
                </button>
              ))}
          </div>
        </>
      )}
      {detail && (
        <CapabilityDetail
          detail={detail}
          {...{ space, market, refresh }}
          close={() => {
            open(undefined);
            if (initialId) location.hash = space ? "space/" + space.id + "/skills" : "skills";
          }}
        />
      )}
      {error && <p role="alert">{error}</p>}
      {!list && !error && <p>正在读取…</p>}
      {visible?.length === 0 && (
        <div className="sg-empty">
          <PackageOpen />
          <p>
            {q || query
              ? "没有匹配的能力"
              : space
                ? "空间还没有可见的能力。"
                : tab === "enabled"
                  ? "还没有启用能力，去「全部可用」选择团队或市场中的版本。"
                  : tab === "updates"
                    ? "暂无待更新的版本。"
                    : "暂无可用能力。"}
          </p>
        </div>
      )}
      <div className="sg-list">
        {visible?.map((i) => (
          <button key={i.id} className="sg-card" onClick={() => inspect(i.id)}>
            <span className="sg-icon">
              <FileCode2 />
            </span>
            <span className="sg-text">
              <b>{i.name}</b>
              <span>
                {i.draft_description || i.description || "已停止团队发布"}
              </span>
              <small>
                {i.runtime === "wiki" ? "Wiki 助手" : types[i.kind]}　·　
                {i.owner}　·　
                {i.draft_author && i.state !== "idle"
                  ? i.draft_author + " 提交"
                  : i.author || "历史版本"}
                {space && i.maintainer ? "　·　维护人 " + i.maintainer : ""}
                {i.distribution
                  ? "　·　" +
                    i.distribution.reduce(
                      (s: number, v: Row) => s + v.total,
                      0,
                    ) +
                    " 人启用"
                  : ""}
                {personal && i.enabled ? "　·　" + i.scope_name : ""}
                {i.listed ? "　·　市场 v" + i.listed : ""}
              </small>
            </span>
            <span className="sg-pills">
              {i.phases?.length > 0 && (
                <span className="sg-pill">{i.phases.join(" · ")}</span>
              )}
              {i.blocked && <span className="sg-pill rejected">已禁用</span>}
              {i.review?.state === "pending" && (
                <span className="sg-pill pending">待市场审核</span>
              )}
              {i.review?.state === "rejected" && (
                <span className="sg-pill rejected">市场退回</span>
              )}
              {i.state && i.state !== "idle" && (
                <span className={"sg-pill " + i.state}>{labels[i.state]}</span>
              )}
              {i.state === "idle" && !i.version && (
                <span className="sg-pill">已停发</span>
              )}
              {!!i.previous && (
                <span className="sg-pill pending">旧版已暂停</span>
              )}
              {!!i.version && (!personal || i.enabled !== i.version) && (
                <span className="sg-pill">
                  {personal && i.enabled ? "可更新至 " : ""}v{i.version}
                </span>
              )}
              {!!i.environment_pins?.length && (
                <span className="sg-pill enabled">
                  {i.environment_pins.length} 个环境已固定
                </span>
              )}
              {!!i.enabled && (
                <span className="sg-pill enabled">
                  <Check />
                  已启用 v{i.enabled}
                </span>
              )}
            </span>
            <ChevronRight />
          </button>
        ))}
      </div>
    </div>
  );
}
