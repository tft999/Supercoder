import { types } from "./Capabilities";
import { useEffect, useRef, useState } from "react";
import { ShieldCheck, Library, FileCode2, X } from "lucide-react";
import { api, type Row } from "./deskApi";
import { Changes } from "./SkillFiles";

const labels: Row = {
  pending: "待审核",
  approved: "已通过",
  rejected: "已退回",
  withdrawn: "已撤回",
  removed: "已下架",
  blocked: "已禁用",
  unlocked: "已解禁",
  remove: "下架",
  block: "紧急禁用",
  unlock: "解除禁用",
};
const kind = (i: Row) =>
  i.kind === "skill" ? types[i.resource_kind] || "Skill" : "知识库";
const files = (v: Row) => ({
  [v.content.startsWith("{") ? "config.json" : "SKILL.md"]: v.content,
  ...v.files,
});
function Review({
  row: r,
  user,
  close,
  done,
}: {
  row: Row;
  user: string;
  close: () => void;
  done: () => void;
}) {
  const el = useRef<HTMLDialogElement>(null);
  const [details, load] = useState<Row>(),
    [comment, write] = useState(""),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  const skill = r.kind === "skill",
    pending = r.state === "pending",
    control = r.control;
  useEffect(() => {
    const node = el.current!;
    node.showModal();
    let active = true;
    if (!control)
      api("/market/review/" + r.id)
        .then((d) => {
          if (active) load(d);
        })
        .catch((e) => {
          if (active) fail(e.message);
        });
    return () => {
      active = false;
      node.close();
    };
  }, [r]);
  async function submit(action: string) {
    wait(true);
    fail("");
    try {
      await api(
        control
          ? "/market/control/" + r.kind + "/" + r.resource
          : "/market/review/" + r.id,
        { action, comment, ...(control ? { revision: r.revision } : {}) },
      );
      done();
    } catch (e: any) {
      fail(e.message);
      wait(false);
    }
  }
  const current = details?.candidate,
    old = details?.before;
  return (
    <dialog
      className="rm-sheet mr-review"
      ref={el}
      onCancel={close}
      aria-label="市场审核详情"
    >
      <div className="line">
        <h3>
          {control ? labels[control] : labels[r.state]} · {r.title}
        </h3>
        <button aria-label="关闭" onClick={close}>
          <X />
        </button>
      </div>
      <small>
        {r.owner} · {kind(r)} {r.applicant && " · " + r.applicant + " 提交"}{" "}
        {r.version > 0 && " · v" + r.version}
      </small>
      {control ? (
        <div className="rm-callout">
          <b>
            {r.impact} {skill ? "人已启用" : "个空间获授权"}
          </b>
          <p>
            {control === "unlock"
              ? skill
                ? "解除后需重新启用，重新上架仍需审核。"
                : "恢复原有成员和已授权空间的访问，重新上架仍需审核。"
              : control === "block"
                ? skill
                  ? "立即下架并清除所有人的启用，包括来源团队。已导出的文件无法收回。"
                  : "立即下架并暂停所有空间访问，包括来源团队。保留历史授权以便解禁后恢复。"
                : skill
                  ? "团队外用户将停止使用市场版，来源团队不受影响。"
                  : "关闭未完成的引用申请，保留已授权空间的访问权限。"}
          </p>
          {r.reason && <p>禁用原因 · {r.reason}</p>}
        </div>
      ) : (
        <>
          {r.comment && (
            <p className="rm-callout">
              {r.reviewer} · {r.comment}
            </p>
          )}
          {!details && !error && <p>读取送审内容…</p>}
          {current && (
            <>
              {pending && (
                <div className="rm-callout">
                  {skill
                    ? "请检查敏感信息、危险操作、适用场景和附件。通过后所有登录用户均可读取完整版本。"
                    : "只审核拟公开的市场介绍。上架不会授予知识库原文访问权限。"}
                  {old && (
                    <p>
                      替换市场 v{r.previous}。
                      {skill
                        ? "旧版外部启用会暂停，需使用者重新确认。"
                        : "未完成的引用申请会关闭。"}
                    </p>
                  )}
                  {r.impact != null && (
                    <small>
                      当前共 {r.impact} {skill ? "人启用" : "个空间获授权"}
                    </small>
                  )}
                </div>
              )}
              {skill ? (
                <>
                  {current.note && <p>版本说明 · {current.note}</p>}
                  {old && (
                    <>
                      <h4>
                        对比市场 v{r.previous} → v{r.version}
                      </h4>
                      <Changes before={files(old)} after={files(current)} />
                    </>
                  )}
                  <h4>送审原文与附件</h4>
                  {Object.entries(files(current)).map(([name, text]) => (
                    <details key={name} open={!old}>
                      <summary>{name}</summary>
                      <pre>{String(text)}</pre>
                    </details>
                  ))}
                </>
              ) : (
                <>
                  {["title", "description", "tags", "example"].map((k, i) => (
                    <section key={k}>
                      <b>{["对外名称", "适用场景", "标签", "示例问题"][i]}</b>
                      {old && old[k] !== current[k] && (
                        <del>{old[k] || "空"}</del>
                      )}
                      <span>{current[k] || "未填写"}</span>
                    </section>
                  ))}
                </>
              )}
            </>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {pending && r.applicant === user ? (
        <p>不能审核自己的申请，请其他管理员处理。</p>
      ) : (
        (control || (pending && current)) && (
          <form onSubmit={(e) => e.preventDefault()}>
            <label>
              {control ? "操作原因" : "审核意见"}
              <textarea
                aria-label="处理意见"
                value={comment}
                onChange={(e) => write(e.target.value)}
                placeholder={
                  control ? "请填写原因" : "退回时必填，团队负责人可见"
                }
                maxLength={400}
              />
            </label>
            <div className="rm-actions">
              {control ? (
                <button
                  className="solid"
                  disabled={busy || !comment.trim()}
                  onClick={() => submit(control)}
                >
                  确认{labels[control]}
                </button>
              ) : (
                <>
                  <button
                    className="outline"
                    disabled={busy || !comment.trim()}
                    onClick={() => submit("reject")}
                  >
                    退回修改
                  </button>
                  <button
                    className="solid"
                    disabled={busy}
                    onClick={() => submit("approve")}
                  >
                    <ShieldCheck />
                    通过并上架
                  </button>
                </>
              )}
            </div>
          </form>
        )
      )}
    </dialog>
  );
}

export function MarketAdmin({
  user,
  query,
  refresh,
}: {
  user: string;
  query: string;
  refresh: () => void;
}) {
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [row, open] = useState<Row>(),
    [tab, select] = useState("待审核");
  useEffect(() => {
    api("/market")
      .then(set)
      .catch((e) => fail(e.message));
  }, []);
  if (!data) return <p>{error || "读取审核记录…"}</p>;
  const buckets: Record<string, Row[]> = {
    待审核: data.reviews.filter((r: Row) => r.state === "pending"),
    已上架: data.resources.filter((r: Row) => r.version),
    已下架: data.resources.filter((r: Row) => !r.version),
    审核记录: data.reviews.filter((r: Row) => r.state !== "pending"),
  };
  const visible = buckets[tab].filter((i) =>
    [i.title, i.owner, i.applicant, kind(i)]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <section className="mr-admin">
      <div className="sg-tabs">
        {Object.entries(buckets).map(([k, rows]) => (
          <button key={k} aria-pressed={k === tab} onClick={() => select(k)}>
            {k} {rows.length}
          </button>
        ))}
      </div>
      {row && (
        <Review
          row={row}
          user={user}
          close={() => open(undefined)}
          done={refresh}
        />
      )}
      {!visible.length && (
        <div className="rm-empty">
          {query
            ? "没有匹配的资源"
            : "暂无" + tab + (tab === "审核记录" ? "" : "资源")}
        </div>
      )}
      {visible.map((i) => (
        <article className="mr-row" key={i.id || i.resource}>
          <span className="rm-icon">
            {i.kind === "skill" ? <FileCode2 /> : <Library />}
          </span>
          <div>
            <b>{i.title}</b>
            {!!i.version && <small>　v{i.version}</small>}
            <small className="mr-meta">
              {kind(i)} · {i.owner}
              {i.applicant
                ? " · " + i.applicant + " · " + i.updated
                : " · " +
                  i.impact +
                  (i.kind === "skill" ? " 人启用" : " 个空间获授权")}
            </small>
            {i.reason && <small>禁用原因 · {i.reason}</small>}
          </div>
          <div className="rm-actions">
            {i.state ? (
              <>
                <small>
                  {i.state === "pending"
                    ? i.previous
                      ? "版本更新"
                      : "首次上架"
                    : labels[i.state] + " · " + (i.reviewer || "系统")}
                </small>
                <button
                  className="outline"
                  onClick={() =>
                    open({
                      ...i,
                      impact: data.resources.find(
                        (s: Row) => s.resource === i.resource,
                      )?.impact,
                    })
                  }
                >
                  {i.state === "pending" ? "审核" : "查看记录"}
                </button>
              </>
            ) : (
              <>
                {!!i.version && (
                  <button onClick={() => open({ ...i, control: "remove" })}>
                    下架
                  </button>
                )}
                <button
                  className={i.reason ? "outline" : "sg-danger"}
                  onClick={() =>
                    open({ ...i, control: i.reason ? "unlock" : "block" })
                  }
                >
                  {i.reason ? "解除禁用" : "紧急禁用"}
                </button>
              </>
            )}
          </div>
        </article>
      ))}
    </section>
  );
}
