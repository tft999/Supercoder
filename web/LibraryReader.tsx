import { Diff } from "./ReaderTools";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  BookOpen,
  FileText,
  Folder,
  FolderOpen,
  Search,
  Plus,
  Star,
  PenLine,
  ArrowRight,
  ArrowLeft,
  ChevronRight,
  ChevronLeft,
  PanelLeft,
  List,
  Maximize2,
  Minimize2,
  X,
  Quote,
  Layers3,
} from "lucide-react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { api, type Row } from "./deskApi";
import "./reader.css";

type Filter = {
  q: string;
  folder: string;
  tag: string;
  order: string;
  source: string;
};
export type Filters = Map<string, Filter>;
const empty: Filter = { q: "", folder: "", tag: "", order: "time", source: "" };
const parts = (path: string) => path.split(/[\\/]+/).filter(Boolean);
function directory(list: Row[]) {
  const paths = new Map<string, number>();
  for (const i of list) {
    const names = parts(i.folder || "");
    for (let n = 1; n <= names.length; n++) {
      const key = names.slice(0, n).join("/");
      paths.set(key, (paths.get(key) || 0) + 1);
    }
  }
  return [...paths].sort(([a], [b]) => a.localeCompare(b, "zh"));
}

// Transform only plain Markdown text. Preserve literal examples, code and authored links.
function references(pages: Row[], refs: Row[], root: string) {
  const names = new Map(pages.map((p) => [p.title, p.id]));
  return () =>
    function walk(node: Row) {
      if (
        !node.children ||
        ["link", "linkReference", "code", "inlineCode"].includes(node.type)
      )
        return;
      node.children = node.children.flatMap((child: Row) => {
        if (child.type !== "text") {
          walk(child);
          return [child];
        }
        const text: string = child.value;
        const result: Row[] = [];
        let offset = 0;
        for (const m of text.matchAll(/\[\[([^\]\n]+)\]\]|\[(\d+)\]/g)) {
          const id = names.get(m[1]);
          const url = id
            ? root + "wiki/" + id
            : m[2] && refs[Number(m[2]) - 1]
              ? "#source-" + m[2]
              : "";
          if (!url) continue;
          if (m.index > offset)
            result.push({ type: "text", value: text.slice(offset, m.index) });
          result.push({
            type: "link",
            url,
            children: [{ type: "text", value: m[1] || m[0] }],
          });
          offset = m.index + m[0].length;
        }
        if (!offset) return [child];
        if (offset < text.length)
          result.push({ type: "text", value: text.slice(offset) });
        return result;
      });
    };
}

function CitationPreview({
  entry,
  library,
  desktop,
}: {
  desktop: boolean;
  entry: Row;
  library: string;
}) {
  const [comparison, compare] = useState<Row>();
  const [expanded, expand] = useState(false);
  const [original, setOriginal] = useState<string>(),
    [error, fail] = useState("");
  useEffect(() => {
    if (!entry.stale || (entry.quote && !desktop) || !entry.available) return;
    let live = true;
    api("/" + library + "/read/" + entry.id)
      .then((doc) => {
        if (!live) return;
        const previous = doc.history.find(
          (v: Row) => v.version === entry.version,
        );
        setOriginal(
          previous?.body.slice(0, 380) || "此版本没有可用的历史正文。",
        );
        if (desktop && previous)
          compare({
            before: previous.body,
            after: doc.body,
            version: doc.version,
          });
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [
    desktop,
    entry.stale,
    entry.quote,
    entry.available,
    library,
    entry.id,
    entry.version,
  ]);
  return (
    <>
      {entry.stale && (
        <p className="issue">引用后原文已更新，请核对两个版本。</p>
      )}
      {(entry.quote || entry.stale) && (
        <>
          <small>
            引用时 · v{entry.version} · {entry.quote ? "原文摘录" : "正文开头"}
          </small>
          <blockquote>
            {entry.quote || error || original || "正在读取历史版本…"}
          </blockquote>
        </>
      )}
      {(!entry.quote || entry.stale) && (
        <>
          <small>
            当前文档{entry.latest && " · v" + entry.latest} · 正文开头
          </small>
          <blockquote>{entry.excerpt || "没有可预览的片段"}</blockquote>
        </>
      )}
      {comparison && (
        <>
          <button aria-expanded={expanded} onClick={() => expand(!expanded)}>
            {expanded ? "收起差异" : "对比全文"} · v{entry.version} → v
            {comparison.version}
          </button>
          {expanded && (
            <Diff before={comparison.before} after={comparison.after} />
          )}
        </>
      )}
    </>
  );
}
function Reading({
  item,
  book,
  docs,
  pages,
  root,
  tools,
  maintainer,
  save,
  focus,
  toggle,
  children,
}: {
  item: Row;
  book: Row;
  docs: Row[];
  pages: Row[];
  root: string;
  tools?: ReactNode;
  maintainer: boolean;
  save: (p: string, d: Row) => void;
  focus: boolean;
  toggle: () => void;
  children: ReactNode;
}) {
  const wiki = item.kind === "wiki";
  const prose = useRef<HTMLDivElement>(null),
    modal = useRef<HTMLDialogElement>(null);
  const [headings, index] = useState<HTMLElement[]>([]),
    [preview, show] = useState<number>();
  useEffect(() => {
    index(Array.from(prose.current!.querySelectorAll<HTMLElement>("h1,h2,h3")));
  }, [item.id]);
  const sources: Row[] = wiki
    ? item.refs.map((id: string) => {
        const doc = docs.find((d) => d.id === id);
        return {
          ...doc,
          ...item.evidence?.find((r: Row) => r.id === id),
          id,
          title: doc?.title || "来源不可用",
          available: !!doc,
          latest: doc?.version,
        };
      })
    : [];
  const related = book.options.wiki
    ? pages.filter((p) =>
        wiki ? item.backlinks.includes(p.id) : p.refs.includes(item.id),
      )
    : [];
  const selected = sources[preview ?? 0];
  const open = (n: number) => {
    show(n);
    modal.current?.showModal();
  };
  return (
    <article className="rd-paper">
      <div className="rd-row rd-actions">
        <a href={root + item.kind}>
          <ArrowLeft />
          {wiki
            ? "全部主题"
            : book.options.category === "faq"
              ? "全部问答"
              : "全部文档"}
        </a>
        <button
          onClick={() => save("/" + book.id + "/star/" + item.id, {})}
          aria-pressed={item.starred}
        >
          <Star fill={item.starred ? "currentColor" : "none"} />
          {item.starred ? "已收藏" : "收藏"}
        </button>
        {wiki && maintainer && (
          <a href={root + "edit/" + item.id}>
            <PenLine />
            修订
          </a>
        )}
        <button
          onClick={toggle}
          title={focus ? "退出专注阅读" : "专注阅读"}
          aria-label={focus ? "退出专注阅读" : "专注阅读"}
        >
          {focus ? <Minimize2 /> : <Maximize2 />}
        </button>
      </div>
      <h2>{item.title}</h2>
      <small>
        {item.author}　·　更新于 {item.updated.slice(0, 16)}　·　v{item.version}
      </small>
      {!wiki && (
        <div className="rd-meta">
          {[item.source, item.folder, ...item.tags.map((t: string) => "#" + t)]
            .filter(Boolean)
            .join("　·　")}
        </div>
      )}
      {tools}
      {sources.some((r) => r.stale) && (
        <p className="issue">来源已更新，请核对最新原文后再采用本主题。</p>
      )}
      {related.length > 0 && (
        <div className="rd-related">
          <BookOpen />
          {wiki ? "反向链接" : "关联 Wiki"}
          {related.map((p) => (
            <a key={p.id} href={root + "wiki/" + p.id}>
              {p.title}
            </a>
          ))}
        </div>
      )}
      {headings.length >= 2 && (
        <details className="rd-toc">
          <summary>
            <List /> 本文目录 · {headings.length}
          </summary>
          {headings.map((h, i) => (
            <button
              key={i}
              onClick={() => h.scrollIntoView({ block: "start" })}
            >
              {h.textContent}
            </button>
          ))}
        </details>
      )}
      <div className="prose rd-prose" ref={prose}>
        <Markdown
          remarkPlugins={[
            gfm,
            references(book.options.wiki ? pages : [], sources, root),
          ]}
          skipHtml
          disallowedElements={["img"]}
          components={{
            a({ href, children }) {
              const n = Number(href?.match(/^#source-(\d+)$/)?.[1]) - 1;
              return sources[n] ? (
                <button
                  className="rd-cite"
                  title={sources[n].title}
                  aria-label={"查看来源 " + (n + 1)}
                  onClick={() => open(n)}
                >
                  {children}
                </button>
              ) : (
                <a href={href}>{children}</a>
              );
            },
          }}
        >
          {item.body}
        </Markdown>
      </div>
      {sources.length > 0 && (
        <section className="rd-sources">
          <h3>
            <Quote />
            来源文档 · {sources.length}
          </h3>
          {sources.map((r, i) => (
            <div key={r.id} className="rd-source">
              <button onClick={() => open(i)}>
                [{i + 1}] {r.title}
                {r.stale ? " · 已更新" : ""}
              </button>
              {r.available && (
                <a href={root + "doc/" + r.id}>
                  打开原文 <ArrowRight />
                </a>
              )}
            </div>
          ))}
          <dialog
            ref={modal}
            aria-label="来源预览"
            className="rd-preview"
            onClose={() => show(undefined)}
          >
            {preview !== undefined && (
              <>
                <div className="line">
                  <small>
                    来源 {preview + 1} / {sources.length}
                  </small>
                  <button
                    aria-label="关闭预览"
                    onClick={() => modal.current?.close()}
                  >
                    <X />
                  </button>
                </div>
                <h3>{selected.title}</h3>
                <CitationPreview
                  desktop={!!tools}
                  key={selected.id}
                  entry={selected}
                  library={book.id}
                />
                <div className="rd-row">
                  <button disabled={!preview} onClick={() => show(preview - 1)}>
                    上一份
                  </button>
                  <button
                    disabled={preview === sources.length - 1}
                    onClick={() => show(preview + 1)}
                  >
                    下一份
                  </button>
                  {selected.available && (
                    <a href={root + "doc/" + selected.id}>
                      打开原文 <ArrowRight />
                    </a>
                  )}
                </div>
              </>
            )}
          </dialog>
        </section>
      )}
      {!tools && !wiki && book.options.wiki && maintainer && (
        <a className="rd-compose" href={root + "compose/" + item.id}>
          <Plus />
          以本资料创建 Wiki 主题
        </a>
      )}
      {children}
    </article>
  );
}

export function LibraryReader({
  book,
  docs,
  pages,
  item,
  tab,
  tools,
  maintainer,
  writable,
  save,
  filters,
  children,
}: {
  book: Row;
  docs: Row[];
  pages: Row[];
  item?: Row;
  tab: string;
  tools?: ReactNode;
  maintainer: boolean;
  writable: boolean;
  save: (p: string, d: Row) => void;
  filters: Filters;
  children: ReactNode;
}) {
  const wiki = tab === "wiki",
    faq = book.options.category === "faq",
    root = "#lib/" + book.id + "/",
    base = root + tab;
  const [filter, set] = useState<Filter>(() => filters.get(base) || empty);
  const [focus, toggle] = useState(false),
    [mobile, expand] = useState(false);
  function change(patch: Partial<Filter>) {
    const next = { ...filter, ...patch };
    set(next);
    filters.set(base, next);
  }
  const all = wiki ? pages : docs;
  const { q, folder, tag, order, source } = filter;
  const cited = new Set(pages.flatMap((p) => p.refs));
  const folders = directory(docs),
    tags = [...new Set<string>(docs.flatMap((i) => i.tags))];
  const list = all.filter((i) => {
    const path = parts(i.folder || "").join("/");
    return (
      (!source || i.refs.includes(source)) &&
      (!folder ||
        (folder === "-"
          ? !path
          : path === folder.slice(1) ||
            path.startsWith(folder.slice(1) + "/"))) &&
      (!tag || i.tags.includes(tag)) &&
      [i.title, i.folder, ...i.tags, ...(i.aliases || [])]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase().trim())
    );
  });
  if (order === "name")
    list.sort((a, b) => a.title.localeCompare(b.title, "zh"));
  const title = wiki ? "主题" : faq ? "问答" : "文档";
  const at = list.findIndex((i) => i.id === item?.id);
  const side = useRef<HTMLElement>(null);
  useEffect(() => {
    const panel = side.current;
    const selected = panel?.querySelector<HTMLElement>("[aria-current=page]");
    if (
      panel &&
      selected &&
      selected.offsetTop + selected.offsetHeight > panel.clientHeight
    )
      panel.scrollTop = selected.offsetTop - panel.clientHeight / 2;
  }, [item?.id, mobile, focus]);
  const Icon = wiki ? BookOpen : FileText;
  const showNew = wiki ? maintainer : writable;
  const filtered = q || folder || tag || source;
  const create = showNew && (
    <button
      className="solid"
      onClick={() => (location.hash = root + (wiki ? "edit" : "add"))}
    >
      <Plus />
      {wiki ? "新建主题" : faq ? "新增问答" : "添加资料"}
    </button>
  );
  const entries = list.map((i) => (
    <a
      className={"rd-entry" + (i.id === item?.id ? " selected" : "")}
      href={base + "/" + i.id}
      key={i.id}
      aria-current={i.id === item?.id ? "page" : undefined}
    >
      <span className={"rd-icon" + (wiki ? " teal" : "")}>
        <Icon />
      </span>
      <span>
        <b>{i.title}</b>
        {!item && (
          <>
            <span className="rd-summary">
              {(i.summary || i.excerpt)?.replace(/^#+\s*/gm, "")}
            </span>
            <small>
              {[
                wiki ? i.refs.length + " 份来源" : i.folder || i.source,
                ...i.tags.map((t: string) => "#" + t),
                i.author,
                i.updated.slice(0, 10),
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          </>
        )}
      </span>
      {!item && <ChevronRight />}
    </a>
  ));
  const reset = filtered && (
    <button onClick={() => change(empty)}>清除筛选</button>
  );
  const none = (
    <div className="rd-none">
      {all.length
        ? "没有匹配项"
        : wiki
          ? "暂无主题，可从文档整理 Wiki。"
          : "这里还没有" + title}
      {reset}
    </div>
  );
  return (
    <section className={"rd-layout" + (focus ? " focus" : "")}>
      {item && !focus && (
        <button
          className="rd-mobile"
          onClick={() => expand(!mobile)}
          aria-expanded={mobile}
        >
          <PanelLeft />
          {mobile ? "收起目录" : "浏览目录"} · {list.length}
        </button>
      )}
      {!focus && (
        <section
          ref={side}
          className={"rd-side" + (item && !mobile ? " compact" : "")}
        >
          <div className="line">
            <b>
              <Layers3 /> {title}目录 · {all.length}
            </b>
            {filtered && <button onClick={() => change(empty)}>重置</button>}
          </div>
          <label className="rd-filter">
            <Search />
            <input
              aria-label={wiki ? "筛选主题" : "筛选资料"}
              type="search"
              placeholder={wiki ? "筛选主题" : "标题、目录或标签"}
              value={q}
              onChange={(e) => change({ q: e.target.value })}
            />
          </label>
          {!wiki && folders.length > 0 && (
            <div className="rd-folders">
              {[
                ["", "全部" + title, docs.length],
                ...folders.map(([path, n]) => [
                  "/" + path,
                  parts(path).at(-1),
                  n,
                ]),
                ...(docs.some((i) => !i.folder)
                  ? [["-", "未分类", docs.filter((i) => !i.folder).length]]
                  : []),
              ].map(([key, name, n]) => (
                <button
                  key={String(key)}
                  aria-pressed={folder === key}
                  title={String(key || name)}
                  style={{
                    paddingLeft:
                      10 +
                      Math.min(5, Math.max(0, parts(String(key)).length - 1)) *
                        12,
                  }}
                  onClick={() => change({ folder: String(key) })}
                >
                  {folder === key ? <FolderOpen /> : <Folder />}
                  <span>{name}</span>
                  <small>{n}</small>
                </button>
              ))}
            </div>
          )}
          {!wiki && tags.length > 0 && (
            <div className="rd-tags">
              {tags.map((t) => (
                <button
                  key={t}
                  aria-pressed={tag === t}
                  onClick={() => change({ tag: tag === t ? "" : t })}
                >
                  #{t}
                </button>
              ))}
            </div>
          )}
          {wiki && (
            <div className="rd-folders">
              <small>按来源文档筛选</small>
              {docs
                .filter((d) => cited.has(d.id))
                .map((d) => (
                  <button
                    key={d.id}
                    aria-pressed={source === d.id}
                    onClick={() =>
                      change({ source: source === d.id ? "" : d.id })
                    }
                  >
                    <FileText />
                    <span>{d.title}</span>
                  </button>
                ))}
              {!pages.length && (
                <a className="rd-search" href={root + "doc"}>
                  浏览来源文档
                </a>
              )}
            </div>
          )}
          {item && (
            <div className="rd-mini">
              {at < 0 && list.length > 0 && (
                <small>
                  当前内容不在筛选结果内。
                  <button onClick={() => change(empty)}>显示全部</button>
                </small>
              )}
              {entries.length ? entries : none}
            </div>
          )}
          {item && create}
        </section>
      )}
      {item ? (
        <div className="rd-content">
          <Reading
            {...{
              book,
              docs,
              pages,
              item,
              root,
              maintainer,
              save,
              focus,
              tools,
            }}
            toggle={() => toggle(!focus)}
          >
            {children}
          </Reading>
          {at >= 0 && list.length > 1 && (
            <div className="rd-turn">
              {at > 0 && (
                <a href={base + "/" + list[at - 1].id}>
                  <ChevronLeft />
                  {list[at - 1].title}
                </a>
              )}
              {at + 1 < list.length && (
                <a href={base + "/" + list[at + 1].id}>
                  {list[at + 1].title}
                  <ChevronRight />
                </a>
              )}
            </div>
          )}
        </div>
      ) : (
        <section className="rd-catalog">
          <div className="rd-row">
            <h2>
              {folder
                ? folder === "-"
                  ? "未分类"
                  : folder.slice(1)
                : "全部" + title}{" "}
              · {list.length}
            </h2>
            <select
              value={order}
              aria-label="排列顺序"
              onChange={(e) => change({ order: e.target.value })}
            >
              <option value="time">最近更新</option>
              <option value="name">按名称</option>
            </select>
            {create}
          </div>
          {entries.length ? entries : none}
        </section>
      )}
    </section>
  );
}
