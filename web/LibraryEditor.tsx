import { useState, useRef, useEffect } from "react";
import {
  BookOpen,
  Settings2,
  MessagesSquare,
  FileText,
  X,
  Plus,
  ScanText,
  Search,
  ShieldCheck,
} from "lucide-react";
import { api, type Row } from "./deskApi";

const panels = [
  ["基本信息", BookOpen],
  ["资料解析", ScanText],
  ["检索策略", Search],
  ["Wiki 维护", Settings2],
  ["权限设置", ShieldCheck],
] as const;
const templates: Record<string, string> = {
  研发规范:
    "围绕技术约束、适用项目、验证步骤整理。区分通用做法和项目特例，引用依据，不推测缺失的规则。",
  故障经验:
    "按现象、排查过程、根因、修复和预防措施整理。标注风险条件并保留故障复盘来源。",
  制度流程:
    "按适用人群、办理步骤、审批条件和例外整理。注明生效日期，制度冲突时保留双方出处。",
};
export function LibraryEditor({
  space,
  book,
  defaults,
  done,
}: {
  space: Row;
  book?: Row;
  defaults: Row;
  done: (r: Row) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [page, P] = useState(0),
    [busy, B] = useState(false),
    [error, E] = useState("");
  const [title, T] = useState(book?.name || ""),
    [prompt, W] = useState(book?.prompt || defaults.prompt);
  const [o, O] = useState<Row>(book?.options || defaults.options);
  const set = (k: string, value: any) => O({ ...o, [k]: value });
  const faq = o.category === "faq";
  const check = (k: string, name: string, hint = "") => (
    <label className="toggle">
      <input
        type="checkbox"
        checked={o[k]}
        onChange={(e) => set(k, e.target.checked)}
      />
      <span>
        {name}
        {hint && <small>{hint}</small>}
      </span>
    </label>
  );
  const number = (
    k: string,
    name: string,
    min: number,
    max: number,
    step = 1,
  ) => (
    <label>
      {name}
      <input
        type="number"
        min={min}
        max={max}
        step={step}
        value={o[k]}
        onChange={(e) =>
          set(k, e.target.value === "" ? "" : Number(e.target.value))
        }
      />
    </label>
  );
  const options = (
    k: string,
    name: string,
    choices: Record<string, string>,
  ) => (
    <label>
      {name}
      <select value={o[k]} onChange={(e) => set(k, e.target.value)}>
        {Object.entries(choices).map(([v, t]) => (
          <option value={v} key={v}>
            {t}
          </option>
        ))}
      </select>
    </label>
  );
  async function submit() {
    if (!title.trim()) {
      P(0);
      E("请填写知识库名称");
      return;
    }
    if (!faq && !o.retrieve_docs && !o.wiki) {
      P(0);
      E("请至少选择一种知识组织方式");
      return;
    }
    if (!faq && o.wiki && !prompt.trim()) {
      P(3);
      E("请填写维护提示词");
      return;
    }
    B(true);
    E("");
    try {
      const r = await api(
        book
          ? "/" + book.id + "/settings"
          : "/spaces/" + space.id + "/libraries",
        { name: title, prompt: prompt.trim() || defaults.prompt, options: o },
      );
      dialog.current?.close();
      done(r);
    } catch (e: any) {
      E(e.message);
    } finally {
      B(false);
    }
  }
  return (
    <>
      <button
        className={book ? "outline" : "solid"}
        onClick={() => {
          P(0);
          E("");
          T(book?.name || "");
          W(book?.prompt || defaults.prompt);
          O(book?.options || defaults.options);
          dialog.current?.showModal();
        }}
      >
        {book ? <Settings2 /> : <Plus />}
        {book ? "编辑知识库" : "新建知识库"}
      </button>
      <dialog
        ref={dialog}
        className="kbmodal"
        onCancel={(e) => {
          if (busy) e.preventDefault();
        }}
      >
        <div className="line modalhead">
          <h3>{book ? "知识库设置" : "新建知识库"}</h3>
          <button
            aria-label="关闭"
            disabled={busy}
            onClick={() => dialog.current?.close()}
          >
            <X />
          </button>
        </div>
        <div className="modalbody">
          <div className="modaltabs">
            {panels.map(
              ([name, Icon], i) =>
                (i !== 3 || (!faq && o.wiki)) &&
                (i !== 1 || !faq) && (
                  <button
                    key={name}
                    onClick={() => P(i)}
                    className={page === i ? "active" : ""}
                  >
                    <Icon />
                    {name}
                  </button>
                ),
            )}
          </div>
          <div className="modalpage" key={page}>
            <h3>{panels[page][0]}</h3>
            {page === 0 && (
              <>
                <small>所属空间　{space.name}</small>
                <div className="types">
                  {[
                    ["document", "文档库", "文件、笔记和网页"],
                    ["faq", "问答库", "标准问题、相似问和答案"],
                  ].map(([id, name, hint]) => (
                    <button
                      key={id}
                      disabled={!!book && o.category !== id}
                      aria-pressed={o.category === id}
                      className={o.category === id ? "active" : "outline"}
                      onClick={() => set("category", id)}
                    >
                      {id === "faq" ? <MessagesSquare /> : <FileText />}
                      <span>
                        {name}
                        <small>{hint}</small>
                      </span>
                    </button>
                  ))}
                </div>
                <label>
                  知识库名称
                  <input
                    autoFocus
                    placeholder="例如：支付接口规范"
                    maxLength={80}
                    value={title}
                    onChange={(e) => T(e.target.value)}
                  />
                </label>
                <label>
                  描述
                  <textarea
                    maxLength={400}
                    value={o.description}
                    placeholder="适用场景、覆盖范围和维护约定"
                    onChange={(e) => set("description", e.target.value)}
                  />
                </label>
                {!faq && (
                  <div>
                    <b>知识组织方式</b>
                    {check(
                      "retrieve_docs",
                      "文档检索",
                      "按标题、标签和原文片段查找资料",
                    )}
                    {check(
                      "wiki",
                      "Wiki 知识组织",
                      "跨文档整理主题、关联来源并构建图谱。关闭后保留原有页面。",
                    )}
                  </div>
                )}
              </>
            )}
            {page === 1 && (
              <>
                <details>
                  <summary>高级分段设置</summary>
                  {options("split", "分段方式", {
                    fixed: "固定长度",
                    paragraph: "优先按段落",
                  })}
                  <div className="types">
                    {number("size", "每块字符数", 128, 4096)}
                    {number("overlap", "重叠字符数", 0, 1024)}
                  </div>
                  <small>
                    重叠不能超过分块长度的
                    80%。保存后后台更新索引，期间仍可查找原文。
                  </small>
                </details>
                {check("summary", "显示摘要", "在列表预览原文开头 120 字")}
                {check(
                  "keep",
                  "保留原文件",
                  "仅影响之后导入的文件，所有拥有本库阅读权限的成员可下载。",
                )}
              </>
            )}
            {page === 2 && (
              <>
                {options("strategy", "匹配方式", {
                  keyword: "关键词 · BM25",
                  vector: "向量 · 余弦相似度",
                  hybrid: "混合匹配 · BM25 和向量",
                })}
                {o.strategy !== "keyword" &&
                  options("embedding_model", "嵌入模型", {
                    local: "本地词项向量 · 离线",
                    ...Object.fromEntries(
                      Object.entries(defaults.models || {}).map(([name, d]) => [
                        name,
                        name +
                          " · " +
                          d +
                          " 维" +
                          (name.includes("VL") ? "（仅文本）" : ""),
                      ]),
                    ),
                  })}
                {check(
                  "rerank",
                  "硅基流动 · BGE 重排序",
                  "对前 12 条候选重新打分",
                )}
                <p>
                  {o.rerank ||
                  (o.strategy !== "keyword" && o.embedding_model !== "local")
                    ? "硅基流动将接收查询词及所选功能所需的文档与 Wiki 文本片段，包括已有资料，可能产生费用。" +
                      (defaults.cloud
                        ? "服务端凭据已配置。"
                        : "服务端尚未配置凭据。")
                    : "本地计算，无需远程模型。"}
                  问答库优先匹配标准问与相似问。
                </p>
                <details>
                  <summary>高级检索设置</summary>
                  {number("limit", "每库最多返回条数", 1, 50)}
                  {number("threshold", "最低匹配分数（0 至 1）", 0, 1, 0.01)}
                </details>
              </>
            )}
            {page === 3 && (
              <>
                {options("mode", "维护方式", {
                  manual: "手工维护",
                  assisted: "Agent 辅助维护",
                })}
                {o.mode === "assisted" && (
                  <>
                    {options("automation", "资料变化时", {
                      off: "仅按需起草",
                      review: "自动整理 · 人工审核后发布",
                      auto: "自动整理并发布 · 冲突和人工修订需审核",
                    })}
                    {o.automation !== "off" && (
                      <p>
                        硅基流动 Qwen2.5-7B
                        将收到本库原文、已有标题和维护提示词。保存后整理存量资料，后续随资料变化更新，可能产生费用。
                        {!defaults.cloud && "服务端尚未配置凭据。"}
                      </p>
                    )}
                    {options("density", "知识抽取粒度", {
                      focused: "精简 · 核心规则",
                      standard: "标准 · 规则和条件",
                      detailed: "详细 · 步骤、案例与例外",
                    })}
                    <div className="inline wrap">
                      {[
                        "技术概念",
                        "业务流程",
                        "组织规范",
                        "实践经验",
                        "风险与例外",
                      ].map((t) => (
                        <button
                          key={t}
                          className={o.focus.includes(t) ? "active" : "outline"}
                          onClick={() =>
                            set(
                              "focus",
                              o.focus.includes(t)
                                ? o.focus.filter((v: string) => v !== t)
                                : [...o.focus, t],
                            )
                          }
                        >
                          {t}
                        </button>
                      ))}
                    </div>
                    <small>
                      自动整理会逐条核对原文摘录。全库输入上限 18000
                      字，超过时请分批选择资料起草。
                    </small>
                  </>
                )}
                <label>
                  本库 Wiki 维护要求（与空间助手配置共同生效）
                  <textarea
                    className="prompt"
                    maxLength={5000}
                    value={prompt}
                    onChange={(e) => W(e.target.value)}
                  />
                </label>
                <div className="inline wrap">
                  {Object.keys(templates).map((t) => (
                    <button key={t} onClick={() => W(templates[t])}>
                      {t}
                    </button>
                  ))}
                  <button onClick={() => W(defaults.prompt)}>恢复默认</button>
                </div>
              </>
            )}
            {page === 4 && (
              <>
                {check(
                  "agent",
                  "允许 Agent 检索和阅读",
                  "仅在成员将知识库加入项目后生效。",
                )}
                {space.kind === "shared" && (
                  <>
                    {check(
                      "members_upload",
                      "允许成员添加资料",
                      "关闭后仅负责人和所有者可投稿。",
                    )}
                    {check(
                      "members_edit",
                      "允许本空间成员编辑资料",
                      "可修改库内正文、答案和分类，正文修改会形成新版本。",
                    )}
                    {!faq &&
                      o.wiki &&
                      check(
                        "members_wiki",
                        "允许本空间成员维护 Wiki",
                        "可查看提示词、发起草稿生成、修订和发布主题。",
                      )}
                    {check(
                      "allow_share",
                      "允许跨空间共享",
                      "关闭前请先撤销所有授权。",
                    )}
                  </>
                )}
                <p>
                  只有本空间的所有者和负责人可以修改配置。跨空间投稿者不能修订已有资料。
                  {space.kind === "personal" ? "个人库不可整库共享。" : ""}
                </p>
              </>
            )}
          </div>
        </div>
        <div className="modalfoot">
          {error && <small role="alert">{error}</small>}
          <button disabled={busy} onClick={() => dialog.current?.close()}>
            取消
          </button>
          <button className="solid" disabled={busy} onClick={submit}>
            {book ? "保存设置" : "创建知识库"}
          </button>
        </div>
      </dialog>
    </>
  );
}

export function Graph({ book }: { book: Row }) {
  const [g, G] = useState<Row>(),
    [focus, F] = useState(""),
    [q, Q] = useState(""),
    [error, E] = useState("");
  useEffect(() => {
    api("/" + book.id + "/graph")
      .then(G)
      .catch((e) => E(e.message));
  }, [book.id]);
  if (!g) return <p>{error || "加载图谱…"}</p>;
  const all: Row[] = g.nodes,
    links: Row[] = g.links;
  const near = new Set(
    links
      .filter((l) => [l.source, l.target].includes(focus))
      .flatMap((l) => [l.source, l.target]),
  );
  const nodes = all.filter((n) =>
    focus
      ? near.has(n.id) || n.id === focus
      : n.title.toLowerCase().includes(q.toLowerCase()),
  );
  const group = [
    nodes.filter((n) => n.kind === "doc"),
    nodes.filter((n) => n.kind === "wiki"),
  ];
  const height = Math.max(
    180,
    70 * Math.max(...group.map((v) => v.length)) + 40,
  );
  const pts = new Map<string, { x: number; y: number }>();
  group.forEach((v, i) =>
    v.forEach((n, j) =>
      pts.set(n.id, {
        x: i ? 555 : 150,
        y: (height * (j + 1)) / (v.length + 1),
      }),
    ),
  );
  const selected = all.find((n) => n.id === focus);
  return (
    <div className="panel">
      <div className="line">
        <input
          type="search"
          placeholder="查找节点"
          value={q}
          onChange={(e) => {
            F("");
            Q(e.target.value);
          }}
        />
        <button
          onClick={() => {
            Q("");
            F("");
          }}
        >
          全图
        </button>
      </div>
      <p>
        文档 {group[0].length} · Wiki {group[1].length}　点击节点查看相邻页面
      </p>
      {selected && (
        <a
          className="chip"
          href={"#lib/" + book.id + "/" + selected.kind + "/" + focus}
        >
          打开「{selected.title}」 →
        </a>
      )}
      {!nodes.length ? (
        <p>没有匹配的文档或主题</p>
      ) : (
        <div className="graphwrap">
          <svg
            viewBox={"0 0 720 " + height}
            style={{ width: "100%", height: "auto", minWidth: 540 }}
          >
            {links.map((l, i) => {
              const a = pts.get(l.source),
                b = pts.get(l.target);
              if (!a || !b) return null;
              return (
                <path
                  key={i}
                  fill="none"
                  stroke="#9bafda"
                  strokeWidth={2}
                  d={
                    a.x === b.x
                      ? `M${a.x} ${a.y} C 330 ${a.y},330 ${b.y},${b.x} ${b.y}`
                      : `M${a.x} ${a.y} L${b.x} ${b.y}`
                  }
                />
              );
            })}
            {nodes.map((n) => {
              const pt = pts.get(n.id)!;
              return (
                <g
                  key={n.id}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") F(n.id);
                  }}
                  onClick={() => F(n.id)}
                  style={{ cursor: "pointer" }}
                >
                  <title>{n.title}</title>
                  <rect
                    x={pt.x - 130}
                    y={pt.y - 20}
                    rx={10}
                    width={260}
                    height={40}
                    stroke={focus === n.id ? "#2358cd" : "#d0dce6"}
                    fill={n.kind === "doc" ? "#e6f6f1" : "#eaf0ff"}
                  />
                  <text
                    x={pt.x}
                    y={pt.y + 5}
                    textAnchor="middle"
                    fill="#254263"
                  >
                    {n.title.slice(0, 16)}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      )}
    </div>
  );
}
