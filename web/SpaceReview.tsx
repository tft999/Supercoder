import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";
import { types } from "./Capabilities";

const labels: Row = { ...types, doc: "文档", wiki: "Wiki" };
const fields = [
  ["outcome", "目标达成与交付", "交付了什么？哪些目标尚未达成？"],
  ["lessons", "可复用经验", "什么条件下有效？记录操作、验证方式和例外。"],
  ["followup", "遗留问题与后续安排", "待跟进事项、负责人和时间（选填）"],
];
const link = (r: Row) =>
  r.library
    ? "#lib/" + r.library + "/" + r.kind + "/" + r.id
    : "#skills/" + r.id;
const key = (r: Row) => r.id + "@" + r.version;

export function SpaceReview({
  space,
  refresh,
}: {
  space: Row;
  refresh: () => void;
}) {
  const p = space.ipd,
    archived = p.status === "已归档",
    lead = space.role === "lead",
    path =
      "/spaces/" + space.id + "/review?project_id=" + encodeURIComponent(p.id);
  const [open, toggle] = useState(archived),
    [d, load] = useState<Row>(),
    [review, set] = useState<Row>(),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [query, search] = useState(""),
    [library, choose] = useState(""),
    [reason, note] = useState(""),
    [dirty, mark] = useState(false);
  useEffect(() => {
    if (!open || d) return;
    let live = true;
    api(path)
      .then((x) => {
        if (live) {
          load(x);
          set(x.review);
        }
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [open, path, d]);
  const options: Row[] = d?.options || [],
    items: Row[] = review?.items || [],
    selected = new Set(items.map(key)),
    available = new Set(options.map(key)),
    missing = items.filter((i) => !available.has(key(i)));
  const book = d?.books.find((b: Row) => b.id === library);
  const matches = options.filter((a) =>
    [a.name, a.source, labels[a.kind]]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  function change(patch: Row) {
    set({ ...review, ...patch });
    mark(true);
    fail("");
  }
  async function submit(action: string) {
    if (!d || busy) return;
    if (
      action === "archive" &&
      !confirm(
        "确认归档并解除项目与工作环境的关联？个人环境、知识范围和已启用能力会保留。" +
          (book
            ? "复盘正文将写入「" + book.name + "」，该库的读者可见。"
            : "本次仅保存在空间内。"),
      )
    )
      return;
    wait(true);
    fail("");
    try {
      const result = await api(path, {
        action,
        revision: p.revision,
        number: d.number,
        edit: d.edit,
        review,
        library,
        reason,
      });
      if (action === "save") {
        load({ ...d, ...result });
        mark(false);
      } else refresh();
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="panel review">
      <div className="line">
        <h3>{archived ? "项目档案" : "复盘与成果沉淀"}</h3>
        {!archived && (
          <button className="outline" onClick={() => toggle(!open)}>
            {open ? "收起" : "查看复盘"}
          </button>
        )}
      </div>
      {!open && (
        <small>整理交付结论、可复用经验和后续安排，归档后全空间可查阅。</small>
      )}
      {open && d && review && (
        <>
          {!archived && d.editable && (
            <fieldset disabled={busy}>
              <div className="review-meta">
                第 {d.number} 次复盘 ·{" "}
                {dirty
                  ? "有未保存的修改"
                  : d.author
                    ? d.author + " 保存于 " + d.updated
                    : "草稿仅项目负责人和空间负责人可见"}
              </div>
              {fields.map(([id, title, hint]) => (
                <label key={id}>
                  {title}
                  <textarea
                    rows={3}
                    maxLength={3000}
                    placeholder={hint}
                    value={review[id]}
                    onChange={(e) => change({ [id]: e.target.value })}
                  />
                </label>
              ))}
              <div className="line">
                <h3>成果建议</h3>
                <small>已选 {items.length} / 40</small>
              </div>
              <small>
                依据本空间的阶段推荐与反馈整理。仅存名称和版本，不复制正文，不自动上架。
              </small>
              {!!missing.length && (
                <p role="alert">
                  {missing.length} 项已变更或不可用。
                  <button
                    onClick={() =>
                      change({
                        items: items.filter((i) => available.has(key(i))),
                      })
                    }
                  >
                    移除失效项
                  </button>
                </p>
              )}
              {options.length > 5 && (
                <input
                  type="search"
                  aria-label="筛选成果"
                  value={query}
                  placeholder="按名称、类型或知识库筛选"
                  onChange={(e) => search(e.target.value)}
                />
              )}
              <div className="review-list">
                {matches.map((a) => (
                  <div className="ipd-row" key={key(a)}>
                    <label>
                      <input
                        type="checkbox"
                        checked={selected.has(key(a))}
                        disabled={!selected.has(key(a)) && items.length >= 40}
                        onChange={(e) =>
                          change({
                            items: e.target.checked
                              ? [...items, { id: a.id, version: a.version }]
                              : items.filter((i) => key(i) !== key(a)),
                          })
                        }
                      />
                      <span>
                        {a.name} · v{a.version}
                        <small>
                          {labels[a.kind]} · {a.source} · {a.reason}
                        </small>
                      </span>
                    </label>
                    <a href={link(a)} target="_blank" rel="noreferrer">
                      核对 ↗
                    </a>
                  </div>
                ))}
                {!matches.length && (
                  <p>
                    {options.length
                      ? "没有匹配的成果"
                      : "暂无可选成果，可以直接保存复盘。"}
                  </p>
                )}
              </div>
              {lead && (
                <label>
                  复盘正文存放位置
                  <select
                    value={library}
                    onChange={(e) => choose(e.target.value)}
                  >
                    <option value="">仅存入项目档案</option>
                    {d.books.map((b: Row) => (
                      <option value={b.id} key={b.id}>
                        同时写入 · {b.name}
                        {b.shared ? "（已共享）" : ""}
                      </option>
                    ))}
                  </select>
                  {book && (
                    <small>
                      仅写入上述三段文字。遵循该库的共享权限、索引和 Wiki
                      维护设置。
                    </small>
                  )}
                </label>
              )}
              <small>
                {lead
                  ? "归档后停止阶段推荐并解除项目关联，保留个人工作环境。"
                  : "保存后，由空间负责人确认归档。"}
              </small>
              <div className="review-buttons">
                <button
                  className="outline"
                  onClick={() => submit("save")}
                  disabled={!!missing.length}
                >
                  保存草稿
                </button>
                {lead && (
                  <button
                    className="solid"
                    disabled={
                      !!missing.length ||
                      !review.outcome.trim() ||
                      !review.lessons.trim()
                    }
                    onClick={() => submit("archive")}
                  >
                    确认归档
                  </button>
                )}
              </div>
            </fieldset>
          )}
          {!d.editable && !d.archives.length && (
            <p>项目归档后，可以在这里查阅复盘和成果清单。</p>
          )}
          {d.archives.map((a: Row, i: number) => (
            <details key={a.number} open={archived && i === 0}>
              <summary>
                第 {a.number} 次归档 · {a.project.phase} · {a.assets.length}{" "}
                项成果
              </summary>
              <small>
                {a.author} · {a.created}　项目负责人 {a.project.manager}
              </small>
              {a.project.goal && <p>项目目标　{a.project.goal}</p>}
              {fields.map(
                ([id, title]) =>
                  a.review[id] && (
                    <div key={id}>
                      <h4>{title}</h4>
                      <p>{a.review[id]}</p>
                    </div>
                  ),
              )}
              {a.assets.map((r: Row) => (
                <div className="ipd-row" key={key(r)}>
                  <div>
                    {labels[r.kind]} · {r.name} v{r.version}
                    <small>{r.reason}</small>
                  </div>
                  <a href={link(r)}>查看当前资源 →</a>
                </div>
              ))}
              {a.document && (
                <a href={"#lib/" + a.library + "/doc/" + a.document}>
                  查看知识库中的复盘 →
                </a>
              )}
            </details>
          ))}
          {archived && lead && (
            <details>
              <summary>重新开启项目</summary>
              <label>
                重启原因
                <input
                  maxLength={400}
                  value={reason}
                  onChange={(e) => note(e.target.value)}
                />
              </label>
              <small>
                恢复到原阶段的进行中状态。历史档案保留，工作环境需重新关联。
              </small>
              <button
                className="outline"
                disabled={busy || !reason.trim()}
                onClick={() => submit("reopen")}
              >
                确认重启
              </button>
            </details>
          )}
        </>
      )}
      {open && !d && !error && <small>正在读取复盘…</small>}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
