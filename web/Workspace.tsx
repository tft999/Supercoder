import { useState, useEffect } from "react";
import { ArrowRight, CheckCheck, Clock3, Layers, History } from "lucide-react";

import "./workspace.css";
type R = Record<string, any>;
const project = (id: string) => "/?project=" + encodeURIComponent(id);
const stamp = (date: string) => date?.slice(0, 10);
const homeSkill = (s: R) =>
  s.versions.flatMap((v: R) => v.activity || []).find((a: R) => a.published);
const marketLink = (s: R, pid: string) => "/?tab=space&skill=" + s.id;
export async function overview(api: any, user: string, admin: boolean) {
  const items: R[] = [];
  const [box, catalog, adminRows] = await Promise.all([
    api("/workspace/inbox"),
    api("/market/skills"),
    admin ? api("/admin/skill-reviews") : [],
  ]);
  for (const n of box.topics ?? [])
    items.push({
      ...n,
      kind: "Skill Wiki",
      url: "/?tab=space&skill=" + n.skill_id + "&view=Skill%20Wiki",
    });
  for (const r of adminRows)
    if (r.state === "pending" && ![r.author, r.actor].includes(user))
      items.push({
        id: r.id,
        title: r.title,
        name: r.project,
        kind: "市场上架",
        admin: r,
      });
  for (const w of box.wiki)
    items.push({
      ...w,
      kind: "Wiki 修订",
      url: project(w.project_id) + "&task=" + w.task_id,
      path:
        "/projects/" +
        w.project_id +
        "/tasks/" +
        w.task_id +
        "/digest/" +
        w.id +
        "/decision",
    });
  for (const r of box.suggestions ?? [])
    items.push({
      ...r,
      kind: "复用反馈",
      reason: r.advice,
      suggestion: true,
      url: project(r.project_id) + "&tab=wiki&page=" + r.page_id,
    });
  const maintenance = (box.maintenance ?? []).map((r: R) => ({
    ...r,
    id: "maintenance/" + r.project_id + "/" + (r.page_id ?? ""),
    kind: "引用维护",
    title: "核对跨项目引用",
    url:
      project(r.project_id) +
      (r.page_id ? "&tab=wiki&page=" + r.page_id : "&tab=references"),
  }));
  items.push(...maintenance.filter((r: R) => r.blocking));
  for (const sh of box.shares)
    items.push({
      ...sh,
      id: [sh.project_id, sh.asset_id, sh.version].join("/"),
      kind: "跨项目共享",
      share: sh,
      path:
        "/projects/" +
        sh.project_id +
        "/shares/" +
        sh.asset_id +
        "/" +
        sh.version +
        "/decision",
    });
  for (const x of box.candidates) {
    if (x.eligible && x.role !== "owner") continue;
    items.push({
      ...x,
      kind: x.eligible ? "公开范围" : "技能验证",
      reason: x.abstract,
      url:
        project(x.project_id) +
        "&tab=skills&candidate=" +
        x.id +
        (x.eligible ? "&submit=1" : ""),
    });
  }
  for (const j of box.jobs)
    items.push({
      ...j,
      kind: "学习异常",
      reason: j.message,
      url: project(j.project_id) + "&tab=settings",
    });
  return {
    items,
    work: box.work,
    catalog,
    drafts: box.drafts ?? [],
    maintenance,
    incomplete: box.drafts == null || box.suggestions == null,
  };
}
function InboxNotice() {
  return (
    <p role="status">
      服务端尚未提供完整审核列表，待办数可能偏低。请更新服务后刷新页面。
    </p>
  );
}
export function Dashboard({ d, go, pid, projects, canReview }: R) {
  const [panel, show] = useState(0);
  if (!d) return <p>正在汇总工作记录…</p>;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  const recent = d.catalog.filter((s: R) =>
    s.versions.some((v: R) => new Date(v.published_at) >= start),
  );
  const shared = d.catalog.filter((s: R) => s.projects > 1 && homeSkill(s));
  return (
    <>
      {d.incomplete && <InboxNotice />}
      <div className="deskStats">
        {[
          [Layers, "可访问项目", projects.length, 3],
          [CheckCheck, "待我处理", d.items.length, 6],
          [History, "本周发布或更新的技能", recent.length, 7],
        ].filter(([, , , i]) => i!==6 || canReview).map(([Icon, name, count, i]) => (
          <button
            key={name}
            aria-expanded={i === 6 ? undefined : panel === i}
            onClick={() => (i === 6 ? go(6) : show(panel === i ? 0 : i))}
          >
            <Icon />
            <span>
              {name}
              <b>{count}</b>
            </span>
            <ArrowRight />
          </button>
        ))}
      </div>
      {panel === 3 && (
        <section>
          <h2>我的项目</h2>
          {projects.map((p: R) => (
            <a key={p.id} className="row" href={project(p.id)}>
              {p.name}
              <small>进入项目 →</small>
            </a>
          ))}
        </section>
      )}
      {panel === 7 && (
        <section>
          <h2>本周技能更新</h2>
          {!recent.length && <p>本周尚未发布新版本。</p>}
          {recent.map((s: R) => (
            <a key={s.id} className="row" href={marketLink(s, pid)}>
              {s.title}
              <small>
                v{s.versions[0].number} · {stamp(s.versions[0].published_at)} →
              </small>
            </a>
          ))}
        </section>
      )}
      {!!d.maintenance.length && (
        <section>
          <h2>跨项目引用维护</h2>
          {d.maintenance.map((r: R) => (
            <a key={r.id} href={r.url} className="row">
              <span>
                {r.name} ·{" "}
                {r.blocking ? "待处理" : r.page_id ? "来源变更" : "可选更新"}
                <small>{r.reason}</small>
              </span>
              <ArrowRight />
            </a>
          ))}
        </section>
      )}
      <div className="deskGrid">
        <section>
          <h2>
            <Clock3 />
            我的最近工作
          </h2>
          {!d.work.length && (
            <p>在 Team Project 完成工作后，可在这里查看进度和交付记录。</p>
          )}
          {d.work.slice(0, 6).map((t: R) => (
            <a
              className="row"
              key={t.id}
              href={project(t.project_id) + "&task=" + t.id}
            >
              <span>
                {t.title}
                <small>
                  {t.name} · {stamp(t.completed_at || t.created_at)}
                </small>
              </span>
              <em>
                {t.status === "open"
                  ? t.desktop_state === "paused"
                    ? "已暂停"
                    : "进行中"
                  : (
                      {
                        applied: "已形成知识",
                        preview: "待审核",
                        rejected: "已退回",
                      } as R
                    )[t.consolidation_status] || "已交付"}
              </em>
            </a>
          ))}
        </section>
        <section>
          <h2>团队技能复用</h2>
          {!shared.length && <p>暂未发现跨项目关联。</p>}
          {shared.map((s: R) => (
            <a className="row" key={s.id} href={marketLink(s, pid)}>
              <span>
                {s.title}
                <small>
                  v{s.versions[0].number} · {s.projects} 个关联项目 ·{" "}
                  {s.pinned_projects} 个项目有任务绑定
                </small>
              </span>
              <ArrowRight />
            </a>
          ))}
        </section>
      </div>
    </>
  );
}
export function Delta({ before, after }: R) {
  const a: string[] = before.split("\n"),
    b: string[] = after.split("\n");
  const counts = (lines: string[]) => {
    const m = new Map<string, number>();
    for (const l of lines) m.set(l, (m.get(l) || 0) + 1);
    return m;
  };
  function changed(x: string[], y: string[]) {
    const m = counts(y);
    return x.filter((l) => {
      const n = m.get(l) || 0;
      m.set(l, n - 1);
      return n < 1;
    });
  }
  const minus = changed(a, b),
    plus = changed(b, a);
  return (
    <div className="delta">
      {minus.map((l, i) => (
        <div key={"d" + i} className="minus">
          − {l}
        </div>
      ))}
      {plus.map((l, i) => (
        <div key={i}>+ {l}</div>
      ))}
      {!minus.length &&
        !plus.length &&
        (before === after ? "正文无变化" : "行顺序已调整，请对照两版正文。")}
    </div>
  );
}
function Draft({ r, c }: R) {
  const [doc, set] = useState<R>(),
    [note, edit] = useState("");
  const path = "/projects/" + r.project_id + "/wiki/pages/" + r.id;
  return (
    <section>
      <small>
        {r.name} · r{r.revision}
      </small>
      <h2>{r.title}</h2>
      {!doc ? (
        <button onClick={() => c.run(async () => set(await c.api(path)))}>
          展开草稿
        </button>
      ) : (
        <>
          <pre>{doc.body}</pre>
          <a href={project(r.project_id) + "&tab=wiki&page=" + r.id}>
            核对来源证据 →
          </a>
          <div className="deskFilters">
            <input
              placeholder="复核意见，退回时必填"
              value={note}
              onChange={(e) => edit(e.target.value)}
            />
            {["approve", "reject"].map((decision) => (
              <button
                key={decision}
                disabled={
                  doc.revision !== r.revision ||
                  (decision === "reject" && !note.trim())
                }
                onClick={() =>
                  c.run(async () => {
                    await c.api(path + "/review", {
                      decision,
                      reviewer: c.user,
                      base_revision: r.revision,
                      comment: note.trim(),
                    });
                    await c.reload();
                  })
                }
              >
                {decision === "approve" ? "验证并通过" : "退回修改"}
              </button>
            ))}
          </div>
          {doc.revision !== r.revision && <p>草稿已有新修订，请刷新待办。</p>}
        </>
      )}
    </section>
  );
}
export function Center({ d, c, Diff, Decision }: R) {
  const [filter, set] = useState("全部"),
    [selected, select] = useState<string[]>([]),
    [note, edit] = useState(""),
    [msg, say] = useState("");
  useEffect(() => {
    select([]);
  }, [d]);
  if (!d) return <p>正在汇总待办…</p>;
  const active =
    filter === "草稿复核" || d.items.some((r: R) => r.kind === filter)
      ? filter
      : "全部";
  const shown = d.items.filter(
    (x: R) => active === "全部" || x.kind === active,
  );
  const chosen = shown.filter((x: R) => selected.includes(x.id));
  function decide(ok: boolean) {
    if (
      !chosen.length ||
      !confirm(
        "确认" +
          (ok ? "批准" : "退回") +
          "以下 " +
          chosen.length +
          " 项？\n" +
          chosen.map((r: R) => r.name + " · " + r.title).join("\n"),
      )
    )
      return;
    c.run(async () => {
      const errors: string[] = [];
      for (const x of chosen) {
        try {
          await c.api(
            x.path,
            x.share
              ? {
                  action: ok ? "approve" : "reject",
                  digest: x.share.digest,
                  reason: note.trim(),
                }
              : { approve: ok, confirmed_by: c.user, reason: note.trim() },
          );
        } catch (e) {
          errors.push(x.title + " · " + (e as Error).message);
        }
      }
      say(
        "已处理 " +
          (chosen.length - errors.length) +
          " 项。" +
          errors.join("；"),
      );
      select([]);
      edit("");
      await c.reload();
    });
  }
  return (
    <>
      <div className="heading">
        <h1>审核中心</h1>
        <button onClick={() => c.run(c.reload)}>刷新待办</button>
      </div>
      {d.incomplete && <InboxNotice />}
      <div className="deskFilters">
        {["全部", ...new Set<string>(d.items.map((r: R) => r.kind))].map(
          (k) => (
            <button
              key={k}
              className={active === k ? "active" : ""}
              onClick={() => {
                select([]);
                set(k);
              }}
            >
              {k} ·{" "}
              {k === "全部"
                ? d.items.length
                : d.items.filter((r: R) => r.kind === k).length}
            </button>
          ),
        )}
        <button
          className={active === "草稿复核" ? "active" : ""}
          onClick={() => {
            select([]);
            set("草稿复核");
          }}
        >
          草稿复核 · {d.drafts.length}
        </button>
      </div>
      {active === "草稿复核" && (
        <>
          <section>
            已入库的 Wiki 可在这里另行复核。草稿不重复计入待办。
          </section>
          {d.drafts.map((r: R) => (
            <Draft key={r.id + r.revision} r={r} c={c} />
          ))}
        </>
      )}
      {msg && <section role="status">{msg}</section>}
      {chosen.length > 0 && (
        <section className="deskBatch">
          <strong>已选 {chosen.length} 项</strong>
          <input
            maxLength={500}
            value={note}
            onChange={(e) => edit(e.target.value)}
            placeholder="审核意见，退回或共享时必填"
          />
          <button
            className="primary"
            disabled={!note.trim() && chosen.some((x: R) => x.share)}
            onClick={() => decide(true)}
          >
            批准所选
          </button>
          <button disabled={!note.trim()} onClick={() => decide(false)}>
            退回修改
          </button>
        </section>
      )}
      {!shown.length && active !== "草稿复核" && (
        <section>
          <h2>
            <CheckCheck />
            暂无待处理事项
          </h2>
          <p>
            项目知识修订、技能验证、公开范围和共享申请会按你的权限显示在这里。
          </p>
        </section>
      )}
      {shown.map((r: R) => (
        <section key={r.id}>
          <div className="heading">
            <em>{r.kind}</em>
            <small>{r.name}</small>
          </div>
          {r.admin ? (
            <Decision r={r.admin} c={c} load={c.reload} />
          ) : (
            <>
              <h2>{r.title}</h2>
              <p>{r.reason}</p>
              {r.share && (
                <>
                  <p>请核对敏感信息和公开范围 · {r.share.applicant} 申请</p>
                  <pre>
                    {JSON.stringify(JSON.parse(r.share.public_json), null, 2)}
                  </pre>
                </>
              )}
              {r.diff != null && (
                <>
                  <p>依据 {r.evidence} 条记录 · 请核对修订与已有知识是否冲突</p>
                  <Diff value={r.diff} />
                </>
              )}
              <div className="deskFilters">
                {r.suggestion &&
                  ["accept", "dismiss"].map((action) => (
                    <button
                      key={action}
                      disabled={
                        action === "accept" && r.version_state === "withdrawn"
                      }
                      onClick={() =>
                        c.run(async () => {
                          await c.api(
                            "/projects/" +
                              r.project_id +
                              "/reuse-suggestions/" +
                              r.id,
                            { action, base_revision: r.revision },
                          );
                          await c.reload();
                        })
                      }
                    >
                      {action === "accept" ? "加入 Wiki 草稿" : "忽略建议"}
                    </button>
                  ))}
                {r.path && (
                  <label>
                    <input
                      type="checkbox"
                      checked={selected.includes(r.id)}
                      onChange={(e) =>
                        select(
                          e.target.checked
                            ? [...selected, r.id]
                            : selected.filter((i) => i !== r.id),
                        )
                      }
                    />{" "}
                    选入审核
                  </label>
                )}
                {r.url && (
                  <a href={r.url}>{r.path ? "查看任务证据" : "前往处理"} →</a>
                )}
              </div>
            </>
          )}
        </section>
      ))}
    </>
  );
}
