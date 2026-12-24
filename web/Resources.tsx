import { useState, useEffect, type FormEvent } from "react";
import { api, type Row } from "./deskApi";
import { FileText, Download, ArrowUpFromLine, Plug } from "lucide-react";
type Save = (p: string, data: Row, next?: (r: Row) => string) => void;
const accept =
  ".txt,.md,.pdf,.docx,.xlsx,.pptx,.csv,.html,.htm,.json,.yaml,.yml,.py,.js,.ts,.go,.java,.cpp,.c,.h,.sql,.rs,.sh,.xml,.log";
const split = (s: any) =>
  String(s || "")
    .split(/[,，\n]/)
    .map((t) => t.trim())
    .filter(Boolean);
async function encode(f: File) {
  if (f.size > 6000000 || !f.size) throw Error("单个文件须非空且不超过 6 MB");
  return new Promise<string>((ok, bad) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",")[1]);
    r.onerror = () => bad(Error("读取失败"));
    r.readAsDataURL(f);
  });
}
export async function download(path: string, name: string) {
  const r = await fetch("/desk" + path, {
    headers: { Authorization: "Bearer " + sessionStorage.token },
  });
  if (!r.ok) {
    alert("无法下载，请检查权限");
    return;
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function meta(data: FormData) {
  return {
    folder: data.get("folder") || "",
    tags: split(data.get("tags")),
    aliases: split(data.get("aliases")),
    exclude: split(data.get("exclude")),
  };
}
function MetaFields({ item, faq }: { item?: Row; faq: boolean }) {
  return (
    <>
      <div className="types">
        <input
          name="folder"
          placeholder="目录，例如 技术/数据库"
          defaultValue={item?.folder}
        />
        <input
          name="tags"
          placeholder="标签，用逗号分隔"
          defaultValue={item?.tags?.join("，")}
        />
      </div>
      {faq && (
        <>
          <input
            name="aliases"
            placeholder="相似问，用逗号分隔"
            defaultValue={item?.aliases?.join("，")}
          />
          <input
            name="exclude"
            placeholder="反例问，精确匹配时排除"
            defaultValue={item?.exclude?.join("，")}
          />
        </>
      )}
    </>
  );
}
export function Organize({
  classificationOnly = false,
  item,
  book,
  save,
}: {
  item: Row;
  book: Row;
  save: Save;
  classificationOnly?: boolean;
}) {
  return (
    <>
      {item.url && (
        <a target="_blank" rel="noreferrer" href={item.url}>
          查看来源网页
        </a>
      )}
      {item.original && (
        <button
          onClick={() =>
            download(
              "/" + book.id + "/original/" + item.id,
              item.title.endsWith("." + item.format)
                ? item.title
                : item.title + "." + item.format,
            )
          }
        >
          <Download />
          原文件
        </button>
      )}
      {(book.role === "lead" ||
        (book.role === "member" && book.options.members_edit)) && (
        <>
          {!classificationOnly && (
            <details>
              <summary>
                {book.options.category === "faq" ? "修订答案" : "修订正文"}
              </summary>
              <form
                className="panel"
                onSubmit={(e) => {
                  e.preventDefault();
                  save("/" + book.id + "/revise/" + item.id, {
                    version: item.version,
                    body: new FormData(e.currentTarget).get("body"),
                  });
                }}
              >
                <textarea name="body" defaultValue={item.body} required />
                <small>
                  仅更新检索正文。保留的原文件不变，请复核引用此资料的 Wiki。
                </small>
                <button className="solid">保存新版本</button>
              </form>
            </details>
          )}
          <details>
            <summary>
              编辑目录、标签{book.options.category === "faq" ? "与问法" : ""}
            </summary>
            <form
              className="panel"
              onSubmit={(e) => {
                e.preventDefault();
                save(
                  "/" + book.id + "/metadata/" + item.id,
                  meta(new FormData(e.currentTarget)),
                );
              }}
            >
              <MetaFields item={item} faq={book.options.category === "faq"} />
              <button className="outline">保存分类</button>
            </form>
          </details>
        </>
      )}
    </>
  );
}

export function Importer({ book, books }: { book: Row; books: Row[] }) {
  const faq = book.options.category === "faq";
  const [mode, M] = useState(faq ? "标准问答" : "手写文档"),
    [report, R] = useState<string[]>([]),
    [busy, B] = useState(false),
    [choices, C] = useState<Row[]>([]),
    [files, L] = useState<File[]>([]);
  const personal = books.filter(
    (b) => b.kind === "personal" && b.options.category === "document",
  );
  useEffect(() => {
    let live = true;
    const load = async () => {
      if (mode === "工作成果") {
        const list = await api("/outputs");
        if (live) C(list);
      }
      if (mode === "个人资料") {
        const list = await Promise.all(
          personal.map((b) => api("/" + b.id + "/items")),
        );
        if (live)
          C(
            list.flatMap((b) =>
              b.items
                .filter((i: Row) => i.kind === "doc")
                .map((i: Row) => ({ ...i, name: b.name + " / " + i.title })),
            ),
          );
      }
    };
    load().catch((e) => {
      if (live) R([e.message]);
    });
    return () => {
      live = false;
    };
  }, [mode]);
  const batch = mode === "上传文件" || mode === "文件夹",
    link = mode === "网页",
    pick = mode === "工作成果" || mode === "个人资料";
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const d = new FormData(e.currentTarget),
      base = "/" + book.id + "/documents";
    const detail = meta(d);
    R([]);
    B(true);
    try {
      let result;
      if (batch) {
        if (!files.length) throw Error("请选择文件");
        for (const f of files) {
          const path = f.webkitRelativePath || f.name;
          const format = f.name.split(".").pop()!.toLowerCase();
          if (
            !accept.split(",").includes("." + format) ||
            path.split("/").some((v) => v.startsWith("."))
          ) {
            R((old) => [...old, "跳过 · " + path]);
            continue;
          }
          try {
            result = await api(base, {
              ...detail,
              folder: [detail.folder, path.split("/").slice(0, -1).join("/")]
                .filter(Boolean)
                .join("/"),
              file: await encode(f),
              title: files.some((other) => other !== f && other.name === f.name)
                ? path
                : f.name,
              format,
            });
            R((old) => [...old, "已导入 · " + path]);
          } catch (err: any) {
            R((old) => [...old, path + " · " + err.message]);
          }
        }
        if (files.length !== 1 || !result) return;
      } else if (pick) {
        const selected = choices.find((i) => i.id === d.get("selected"));
        if (!selected) throw Error("请选择资料");
        if (mode === "个人资料") {
          if (
            !confirm(
              "将所选文档全文复制到该共享库？副本可被有权访问本库的成员阅读。",
            )
          )
            return;
          result = await api(
            "/" + selected.library + "/contribute/" + selected.id,
            { library: book.id },
          );
        } else
          result = await api(base, {
            ...detail,
            title: selected.name,
            artifact: selected.id,
          });
      } else
        result = await api(base, {
          ...detail,
          title: d.get("title"),
          faq,
          ...(link ? { url: d.get("url") } : { body: d.get("body") }),
        });
      location.hash = "lib/" + book.id + "/doc/" + result.id;
    } catch (err: any) {
      R([err.message]);
    } finally {
      B(false);
    }
  }
  return (
    <div>
      <div className="inline wrap">
        {(faq
          ? ["标准问答"]
          : [
              "手写文档",
              "上传文件",
              "文件夹",
              "网页",
              "工作成果",
              ...(book.kind === "shared" &&
              book.direct &&
              book.role !== "contribute"
                ? ["个人资料"]
                : []),
            ]
        ).map((v) => (
          <button
            disabled={busy}
            key={v}
            className={v === mode ? "active" : "outline"}
            onClick={() => {
              C([]);
              M(v);
              R([]);
              L([]);
            }}
          >
            {v}
          </button>
        ))}
      </div>
      <form className="panel" key={mode} onSubmit={submit}>
        <h3>{faq ? "新建标准问答" : mode}</h3>
        {batch ? (
          <>
            <input
              required
              type="file"
              multiple
              {...(mode === "文件夹" ? { webkitdirectory: "" } : { accept })}
              onChange={(e) => L(Array.from(e.target.files || []))}
            />
            <small>
              每份最多 6 MB · 支持
              PDF、DOCX、XLSX、PPTX、CSV、HTML、Markdown、纯文本、JSON、YAML
              和常见源码。跳过隐藏文件。
              {book.options.keep ? "会保留原文件。" : "只保存提取的文字。"}
            </small>
            {files.length > 0 && (
              <p>
                已选择 {files.length} 个文件。请核对是否包含敏感资料。
                <br />
                {files.map((f) => f.webkitRelativePath || f.name).join("、")}
              </p>
            )}
          </>
        ) : pick ? (
          <select name="selected" required>
            <option value="">选择要导入的资料</option>
            {choices.map((i) => (
              <option key={i.id} value={i.id}>
                {i.name} {i.task} {mode === "工作成果" ? "v" + i.version : ""}
              </option>
            ))}
          </select>
        ) : (
          <>
            <input
              name="title"
              placeholder={faq ? "标准问题" : "文档标题"}
              required
              maxLength={160}
            />
            {link ? (
              <>
                <input name="url" type="url" required placeholder="https://…" />
                <small>
                  仅获取公开 HTTPS 网页正文，不携带登录信息，不执行网页脚本。
                </small>
              </>
            ) : (
              <textarea
                name="body"
                required
                placeholder={faq ? "填写标准答案" : "直接填写经验、规范或笔记"}
              />
            )}
          </>
        )}
        {mode !== "个人资料" && <MetaFields faq={faq} />}
        <button className="solid" disabled={busy}>
          {busy
            ? "处理中…"
            : faq
              ? "保存问答"
              : batch
                ? "确认导入"
                : pick
                  ? "导入所选资料"
                  : "保存文档"}
        </button>
        {report.map((x, i) => (
          <small key={i}>{x}</small>
        ))}
        {!!report.length && (
          <a href={"#lib/" + book.id + "/doc"}>返回资料列表</a>
        )}
      </form>
    </div>
  );
}

function category(name: string) {
  const v = name.split(".").pop()?.toLowerCase();
  return (
    v &&
    (["png", "gif", "jpg", "jpeg", "webp"].includes(v)
      ? "图片"
      : ["csv", "xlsx"].includes(v)
        ? "表格"
        : v === "pptx"
          ? "演示文稿"
          : ["json", "yaml", "yml"].includes(v)
            ? "数据"
            : ["htm", "html"].includes(v)
              ? "网页"
              : "文档")
  );
}
export function Outputs({
  books,
  save,
  contexts,
  project,
  initial,
}: {
  books: Row[];
  save: Save;
  contexts: Row[];
  project: string;
  initial?: string;
}) {
  const [list, L] = useState<Row[]>([]),
    [error, E] = useState(""),
    [q, Q] = useState(""),
    [kind, K] = useState("全部"),
    [active, A] = useState<Row>(),
    [preview, P] = useState(""),
    [adding, D] = useState(initial === "new"),
    [busy, B] = useState(false);
  const load = () =>
    api("/outputs")
      .then(L)
      .catch((e) => E(e.message));
  useEffect(() => {
    api("/outputs")
      .then((list: Row[]) => {
        L(list);
        if (initial && initial !== "new")
          A(
            list.find(
              (i) => i.id === initial && (!project || i.project_id === project),
            ),
          );
      })
      .catch((e) => E(e.message));
  }, []);
  const targets = books.filter(
    (b) =>
      b.options.category === "document" &&
      (b.role === "lead" ||
        (b.options.members_upload &&
          ["member", "contribute"].includes(b.role))),
  );
  useEffect(() => {
    let live = true;
    P("");
    if (!active) return;
    let image = "";
    const path = "/outputs/" + active.id + "/file";
    if (category(active.name) === "图片")
      fetch("/desk" + path, {
        headers: { Authorization: "Bearer " + sessionStorage.token },
      })
        .then((r) => {
          if (!r.ok) throw Error();
          return r.blob();
        })
        .then((blob) => {
          if (live) {
            image = URL.createObjectURL(blob);
            P(image);
          }
        })
        .catch(() => {
          if (live) P("无法预览");
        });
    else
      api(path + "?preview=true")
        .then((r) => {
          if (live) P(r.text || "无文本");
        })
        .catch(() => {
          if (live) P("该文件仅支持下载");
        });
    return () => {
      live = false;
      if (image) URL.revokeObjectURL(image);
    };
  }, [active]);
  const filtered = list.filter(
    (i) =>
      (!project || i.project_id === project) &&
      (kind === "全部" || category(i.name) === kind) &&
      (i.name + " " + i.task).toLowerCase().includes(q.toLowerCase()),
  );
  return (
    <>
      <div className="line">
        <h1>工作成果</h1>
        <button className="solid" onClick={() => D(!adding)}>
          <ArrowUpFromLine />
          {adding ? "收起" : "登记成果"}
        </button>
      </div>
      <p>
        仅自己可见。按工作环境、任务和文件名保留版本，选定入库后才参与检索。
      </p>
      <select
        aria-label="筛选工作环境"
        value={project}
        onChange={(e) => (location.hash = "outputs/" + e.target.value)}
      >
        <option value="">全部环境</option>
        {contexts.map((c) => (
          <option value={c.id} key={c.id}>
            {c.name}
          </option>
        ))}
      </select>
      {adding && (
        <form
          className="panel"
          onSubmit={async (e) => {
            e.preventDefault();
            const d = new FormData(e.currentTarget),
              file = d.get("file") as File;
            B(true);
            E("");
            try {
              await api("/outputs", {
                name: file.name,
                task: d.get("task"),
                project_id: d.get("project_id"),
                file: await encode(file),
              });
              D(false);
              await load();
            } catch (err: any) {
              E(err.message);
            } finally {
              B(false);
            }
          }}
        >
          <input required type="file" name="file" />
          <select
            name="project_id"
            aria-label="关联工作环境"
            defaultValue={project || contexts.find((c) => c.active)?.id}
          >
            <option value="">不关联工作环境</option>
            {contexts.map((c) => (
              <option value={c.id} key={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <input name="task" placeholder="关联任务或会话名称（可选）" />
          <button className="solid" disabled={busy}>
            保存到工作成果
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="inline">
        <input
          type="search"
          placeholder="搜索文件名或任务"
          value={q}
          onChange={(e) => Q(e.target.value)}
        />
        <select value={kind} onChange={(e) => K(e.target.value)}>
          {["全部", "文档", "表格", "演示文稿", "图片", "网页", "数据"].map(
            (x) => (
              <option key={x}>{x}</option>
            ),
          )}
        </select>
      </div>
      <div className={active ? "split" : ""}>
        <div className="panel list">
          {filtered.map((i) => (
            <button
              className={"item " + (i.id === active?.id ? "active" : "")}
              key={i.id}
              onClick={() => A(i)}
            >
              <FileText />
              <span>
                {i.name}
                <small>
                  {contexts.find((c) => c.id === i.project_id)?.name ||
                    "未关联"}{" "}
                  · v{i.version} · {i.task || category(i.name)} · {i.created}
                </small>
              </span>
            </button>
          ))}
          {!filtered.length && (
            <p>暂无匹配的成果。可登记文件，或在工具箱开启 Agent 成果登记。</p>
          )}
        </div>
        {active && (
          <article className="panel">
            <h3>{active.name}</h3>
            <div className="inline wrap">
              <button
                onClick={() =>
                  download("/outputs/" + active.id + "/file", active.name)
                }
              >
                <Download />
                下载
              </button>
              <button
                onClick={() =>
                  confirm("删除该版本？已保存到知识库的副本不会被删除。") &&
                  save("/outputs/" + active.id + "/remove", {})
                }
              >
                删除此版本
              </button>
            </div>
            {preview.startsWith("blob:") ? (
              <img className="outputimage" src={preview} />
            ) : (
              <pre className="outputtext">{preview || "读取中…"}</pre>
            )}
            {category(active.name) !== "图片" && (
              <form
                className="inline wrap"
                onSubmit={(e) => {
                  e.preventDefault();
                  const id = new FormData(e.currentTarget).get("library");
                  const target = targets.find((b) => b.id === id)!;
                  if (
                    target.kind === "shared" &&
                    !confirm("确认将此成果保存到共享库 " + target.name + "？")
                  )
                    return;
                  save(
                    "/" + id + "/documents",
                    { artifact: active.id, title: active.name },
                    (r) => "lib/" + id + "/doc/" + r.id,
                  );
                }}
              >
                <select name="library" required>
                  {targets.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.owner} / {b.name}
                    </option>
                  ))}
                </select>
                <button className="solid">保存到知识库</button>
              </form>
            )}
          </article>
        )}
      </div>
    </>
  );
}

export function Toolbox({ state, save }: { state: Row; save: Save }) {
  const [info, I] = useState<Row>(),
    [error, E] = useState("");
  const current = state.contexts.find((c: Row) => c.active);
  const check = () =>
    api("/toolbox")
      .then(I)
      .catch((e) => E(e.message));
  useEffect(() => {
    check();
  }, []);
  return (
    <>
      <h1>工具箱</h1>
      <div className="panel">
        <div className="line">
          <h3>
            <Plug />
            Supercoder MCP
          </h3>
          <button onClick={check}>刷新记录</button>
        </div>
        <p>工作台账号　{state.user}</p>
        <p>
          {info?.clients.length
            ? "上次客户端自检　" + info.clients[0].last_seen
            : "暂无客户端自检记录"}
        </p>
        <small>
          在已绑定账号的 Harness 或 Codex 中调用
          library_check_connection，随后刷新记录。这里显示最近一次请求时间，无法判断客户端是否持续在线。
        </small>
        {error && <p>{error}</p>}
      </div>
      <form
        className="panel"
        onSubmit={(e) => {
          e.preventDefault();
          const d = new FormData(e.currentTarget);
          save("/toolbox/" + current.id, {
            search: d.has("search"),
            artifacts: d.has("artifacts"),
          });
        }}
      >
        <h3>默认环境 · {current.name}</h3>
        <label className="choice">
          <input
            type="checkbox"
            defaultChecked={state.tools.search}
            name="search"
          />
          知识检索和阅读
        </label>
        <small>library_context · library_search · library_read</small>
        <label className="choice">
          <input
            type="checkbox"
            defaultChecked={state.tools.artifacts}
            name="artifacts"
          />
          允许 Agent 登记文本成果
        </label>
        <small>artifact_register · 需要用户确认，不扫描本地工作目录。</small>
        <button className="solid">保存工具配置</button>
      </form>
      <h2>Agent 可用知识库</h2>
      {state.books
        .filter(
          (b: Row) =>
            state.tools.search &&
            b.options.agent &&
            current.libraries.includes(b.id),
        )
        .map((b: Row) => (
          <a className="item" key={b.id} href={"#lib/" + b.id + "/doc"}>
            {b.owner} / {b.name}
          </a>
        ))}
      <a href="#environments">管理各环境的工具与知识库 →</a>
    </>
  );
}
