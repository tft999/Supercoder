import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ArrowUpRight, History, PenLine, Quote, Send, X } from "lucide-react";
import { diffLines } from "diff";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { api, type Row } from "./deskApi";
import "./readerTools.css";

export function Diff({ before, after }: { before: string; after: string }) {
  const parts = useMemo(
    () =>
      diffLines(before, after, {
        timeout: 100,
        maxEditLength: 1500,
        stripTrailingCr: true,
      }),
    [before, after],
  );
  if (before === after) return <p>两个版本的正文相同。</p>;
  if (!parts)
    return (
      <div className="rt-pair">
        <pre>{before}</pre>
        <pre>{after}</pre>
      </div>
    );
  return (
    <div className="rt-changes">
      {parts.map((part, i) => (
        <pre
          key={i}
          data-op={part.added ? "add" : part.removed ? "remove" : "same"}
        >
          <span>{part.added ? "+" : part.removed ? "−" : " "}</span>
          {part.value}
        </pre>
      ))}
    </div>
  );
}

function Window({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog
      className="rt-window"
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <header className="line">
        <h2>{title}</h2>
        <button aria-label="关闭面板" onClick={close}>
          <X />
        </button>
      </header>
      {children}
    </dialog>
  );
}

export function Draft({
  value,
  change,
  original,
  wiki = false,
}: {
  value: string;
  change: (v: string) => void;
  original: string;
  wiki?: boolean;
}) {
  const [mode, set] = useState("preview");
  return (
    <div className="rt-draft">
      <div className="line">
        <b>Markdown 正文 · {value.length} 字符</b>
        <div className="rt-tabs">
          <button
            type="button"
            aria-pressed={mode === "preview"}
            onClick={() => set("preview")}
          >
            实时预览
          </button>
          <button
            type="button"
            aria-pressed={mode === "changes"}
            onClick={() => set("changes")}
          >
            查看改动
          </button>
        </div>
      </div>
      <div className="rt-pair">
        <textarea
          aria-label="Markdown 正文"
          name="body"
          required
          maxLength={wiki ? 200000 : 500000}
          value={value}
          onChange={(e) => change(e.target.value)}
          placeholder={
            wiki
              ? "用 [1] 标注来源，用 [[主题名]] 链接其他 Wiki 主题。"
              : "输入正文"
          }
        />
        <div className="rt-preview">
          {mode === "preview" ? (
            <div className="prose">
              <Markdown
                skipHtml
                disallowedElements={["img", "a"]}
                unwrapDisallowed
                remarkPlugins={[gfm]}
              >
                {value}
              </Markdown>
            </div>
          ) : (
            <>
              <small>− 原文　＋ 新内容</small>
              <Diff before={original} after={value} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function Revise({
  book,
  item,
  close,
  reload,
}: {
  book: Row;
  item: Row;
  close: () => void;
  reload: () => void;
}) {
  const [base, setBase] = useState(item),
    [value, change] = useState<string>(item.body);
  const [latest, compare] = useState<Row>(),
    [busy, wait] = useState(false),
    [error, fail] = useState("");
  async function submit() {
    if (busy) return;
    wait(true);
    fail("");
    try {
      await api("/" + book.id + "/revise/" + item.id, {
        version: base.version,
        body: value,
      });
      close();
      reload();
    } catch (e: any) {
      fail(e.message);
      try {
        const current = await api("/" + book.id + "/read/" + item.id);
        if (current.version !== base.version) compare(current);
      } catch {
        /* Keep the draft available when the library cannot be re-read. */
      }
    } finally {
      wait(false);
    }
  }
  return (
    <Window
      title={book.options.category === "faq" ? "修订答案" : "修订正文"}
      close={() => {
        if (!busy && (value === item.body || confirm("放弃未保存的修改？")))
          close();
      }}
    >
      <h3>
        {item.title} · v{base.version}
      </h3>
      {error && <p role="alert">{error}</p>}
      {latest && (
        <div className="rt-warning">
          <b>最新正文 v{latest.version} 与你的草稿</b>
          <Diff before={latest.body} after={value} />
          <button
            onClick={() => {
              setBase(latest);
              compare(undefined);
              fail("");
            }}
          >
            保留草稿，以 v{latest.version} 为对比基准
          </button>
        </div>
      )}
      <fieldset disabled={busy}>
        <Draft value={value} change={change} original={base.body} />
        <footer className="line">
          <small>
            仅更新正文，原文件保持不变。引用旧版的 Wiki 将提示复核。
          </small>
          <button
            className="solid"
            disabled={!!latest || !value.trim() || value === base.body}
            onClick={submit}
          >
            保存新版本
          </button>
        </footer>
      </fieldset>
    </Window>
  );
}

type Save = (path: string, data: Row, next?: (r: Row) => string) => void;
export function sourceVersions(refs: string[], docs: Row[]) {
  return Object.fromEntries(
    refs.map((id) => [id, docs.find((d) => d.id === id)?.version]),
  );
}

function Versions({
  item,
  docs,
  book,
  canEdit,
  close,
  save,
}: {
  item: Row;
  docs: Row[];
  book: Row;
  canEdit: boolean;
  close: () => void;
  save: Save;
}) {
  const [selected, pick] = useState<Row>(item.history[0]);
  const [show, view] = useState(false);
  const wiki = item.kind === "wiki";
  const versions = sourceVersions(selected.refs, docs);
  function restore() {
    if (
      !confirm(
        "将 v" +
          selected.version +
          " 的正文" +
          (wiki
            ? "和来源列表复制为新版本，引用以当前原文版本为准"
            : "复制为新版本") +
          "？",
      )
    )
      return;
    close();
    save("/" + book.id + (wiki ? "/pages" : "/revise/" + item.id), {
      version: item.version,
      body: selected.body,
      ...(wiki
        ? {
            title: item.title,
            refs: selected.refs,
            ...(book.reader_revisions ? { source_versions: versions } : {}),
          }
        : {}),
    });
  }
  return (
    <Window title="版本历史" close={close}>
      <h3>{item.title}</h3>
      <div className="rt-versions">
        <div>
          {item.history.map((r: Row) => (
            <button
              key={r.version}
              aria-pressed={r.version === selected.version}
              onClick={() => pick(r)}
            >
              <b>
                v{r.version} · {r.author}
              </b>
              <small>{r.updated.slice(0, 16)}</small>
            </button>
          ))}
        </div>
        <div>
          <div className="line">
            <b>
              {show
                ? "历史正文 v" + selected.version
                : "v" + selected.version + " → 当前 v" + item.version}
            </b>
            <button onClick={() => view(!show)}>
              {show ? "对比当前版本" : "查看历史正文"}
            </button>
          </div>
          {wiki && (
            <div className="rt-basis">
              {selected.refs.map((id: string, i: number) => {
                const was = selected.evidence?.find(
                  (r: Row) => r.id === id,
                )?.version;
                return (
                  <div key={id}>
                    [{i + 1}]{" "}
                    {docs.find((d) => d.id === id)?.title || "来源不可用"} ·{" "}
                    {was ? "引用 v" + was : "未记录引用版本"}
                    {versions[id] ? " · 当前 v" + versions[id] : ""}
                  </div>
                );
              })}
            </div>
          )}
          {show ? (
            <pre className="rt-body">{selected.body}</pre>
          ) : (
            <>
              <small>− 历史内容　＋ 当前内容</small>
              <Diff before={selected.body} after={item.body} />
            </>
          )}
        </div>
      </div>
      {canEdit && (
        <footer className="line">
          <small>保留全部版本记录。</small>
          <button
            disabled={wiki && selected.refs.some((id: string) => !versions[id])}
            onClick={restore}
          >
            恢复 v{selected.version} 为新版本
          </button>
        </footer>
      )}
    </Window>
  );
}

export function ReaderTools({
  book,
  item,
  docs,
  editor,
  maintainer,
  save,
  reload,
  contribute,
}: {
  book: Row;
  item: Row;
  docs: Row[];
  editor: boolean;
  maintainer: boolean;
  save: Save;
  reload: () => void;
  contribute?: ReactNode;
}) {
  const [panel, set] = useState("");
  const close = () => set("");
  const wiki = item.kind === "wiki";
  return (
    <>
      <div className="rt-bar">
        {!wiki && editor && (
          <button onClick={() => set("edit")}>
            <PenLine />
            {book.options.category === "faq" ? "修订答案" : "修订正文"}
          </button>
        )}
        {wiki && item.refs.length > 0 && (
          <button
            onClick={(e) =>
              e.currentTarget
                .closest("article")
                ?.querySelector(".rd-sources")
                ?.scrollIntoView({ block: "center" })
            }
          >
            <Quote />
            来源证据 · {item.refs.length}
          </button>
        )}
        {!wiki && maintainer && book.options.wiki && (
          <a href={"#lib/" + book.id + "/compose/" + item.id}>
            创建 Wiki <ArrowUpRight />
          </a>
        )}
        {!!item.history.length && (
          <button onClick={() => set("history")}>
            <History />
            版本历史 · {item.history.length}
          </button>
        )}
        {contribute && (
          <button
            aria-expanded={panel === "contribute"}
            onClick={() => set(panel === "contribute" ? "" : "contribute")}
          >
            <Send />
            贡献到共享空间
          </button>
        )}
      </div>
      {panel === "edit" && <Revise {...{ book, item, close, reload }} />}
      {panel === "history" && (
        <Versions
          {...{ book, item, docs, save, close }}
          canEdit={wiki ? maintainer : editor}
        />
      )}
      {panel === "contribute" && contribute}
    </>
  );
}
