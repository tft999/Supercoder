import { Delta } from "./Workspace";
import { useEffect, useState } from "react";
import { Options } from "./SkillReview";
type R = Record<string, any>;
const kindName = (k: string) => (k === "raw" ? "Raw 摘要" : "项目 Wiki 摘要");
const status = (k: string) =>
  (({ pending: "待平台审批", published: "已上架", returned: "已退回" }) as R)[
    k
  ];
const flip = (a: string[], k: string) =>
  a.includes(k) ? a.filter((i) => i !== k) : [...a, k];
function Tabs({ items, value, onChange }: R) {
  return (
    <div className="skillTabs">
      {items.map((t: string, i: number) => (
        <button
          key={t}
          className={i === value ? "primary" : ""}
          onClick={() => onChange(i)}
        >
          {t}
        </button>
      ))}
    </div>
  );
}
function Report({ r }: R) {
  const a = r.advice || r.plan?.advice;
  return (
    <div className="skillReview">
      <strong>
        {r.recommendation} · 固定用例 {r.before} → {r.after} /{" "}
        {r.checks.fixed.length}
      </strong>
      {r.reasons.map((s: string) => (
        <p key={s}>{s}</p>
      ))}
      <p>
        Agent 建议 ·{" "}
        {a?.error || (a?.suggestion ? a.case + " · " + a.suggestion : "未运行")}
      </p>
      {[
        ["fixed", "固定用例"],
        ["repeat", "重复验证"],
        ["dynamic", "动态场景"],
      ].map(([k, name]) =>
        r.checks[k]?.length ? (
          <details key={k} open={k === "fixed"}>
            <summary>
              {name} · {r.checks[k].length} 项
            </summary>
            <table>
              <thead>
                <tr>
                  <th>用例</th>
                  <th>基线</th>
                  <th>候选</th>
                </tr>
              </thead>
              <tbody>
                {r.checks[k].map((x: R, i: number) => (
                  <tr key={i}>
                    <td>{x.case}</td>
                    <td>{x.baseline ? "通过" : "失败"}</td>
                    <td>{x.candidate ? "通过" : "失败"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        ) : (
          <small key={k}>{name} · 未运行</small>
        ),
      )}
    </div>
  );
}
function Shelf({ rows, render, empty, initial }: R) {
  const [id, set] = useState(""),
    [q, search] = useState("");
  const filtered = rows.filter((r: R) =>
    [r.title, r.project, r.actor, r.wiki?.[0]?.body, r.versions?.[0].project]
      .join(" ")
      .toLowerCase()
      .includes(q.toLowerCase()),
  );
  const r = filtered.find((x: R) => x.id === (id || initial)) || filtered[0];
  return (
    <div className="skillShelf">
      <section className="skillIndex">
        <label>
          <input
            placeholder="搜索技能或来源项目"
            value={q}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        {filtered.map((x: R) => (
          <button
            key={x.id}
            className={r === x ? "picked" : ""}
            onClick={() => set(x.id)}
          >
            {x.title}
            <small>
              {x.versions
                ? "v" + x.versions[0].number + " · " + x.versions[0].project
                : x.project +
                  " · " +
                  (x.baseline
                    ? "演化 v" + (x.baseline.number + 1)
                    : "首次提案")}
            </small>
          </button>
        ))}
      </section>
      <section className="skillDoc">
        {r ? <div key={r.id}>{render(r)}</div> : q ? "没有匹配结果" : empty}
      </section>
    </div>
  );
}
export function Decision({ r, c, load }: R) {
  const [reason, set] = useState("");
  const own = [r.author, r.actor].includes(c.user);
  function decide(approve: boolean) {
    c.run(async () => {
      await c.api("/admin/skill-reviews/" + r.id + "/decision", {
        approve,
        digest: r.reviewed_digest,
        reason,
      });
      await load();
    });
  }
  return (
    <>
      <div className="skillMeta">
        {status(r.state)} · {r.project} · {r.actor} 提交 · {r.submitted_at}
      </div>
      <h2>{r.title}</h2>
      <p>{r.wiki}</p>
      {r.previous_body && (
        <details open>
          <summary>上版正文 · v{r.baseline.number}</summary>
          <pre>{r.previous_body}</pre>
        </details>
      )}
      {r.previous_body && (
        <>
          <h3>相对上版的改动</h3>
          <Delta before={r.previous_body} after={r.body} />
        </>
      )}
      <h3>拟发布正文</h3>
      <pre>{r.body}</pre>
      <small>
        依据来自项目 Wiki{" "}
        {r.source_revisions.map((x: number) => "r" + x).join("、")} ·
        仅展示项目授权的摘要
      </small>
      {["project_wiki", "raw"].map(
        (k) =>
          r[k] && (
            <p key={k}>
              {kindName(k)} · {r[k]}
            </p>
          ),
      )}
      <Report r={r.report} />
      {r.state === "pending" ? (
        own ? (
          <p>本人提案需由其他管理员审批。</p>
        ) : (
          <>
            {r.outdated && <p>市场已有新版，请退回后重新对照。</p>}
            <textarea
              placeholder="审核意见，退回时必填"
              value={reason}
              onChange={(e) => set(e.target.value)}
            />
            <div className="reviewDecisions">
              <button
                className="primary"
                disabled={!r.report.eligible || r.outdated}
                onClick={() => decide(true)}
              >
                批准并上架
              </button>
              <button disabled={!reason.trim()} onClick={() => decide(false)}>
                退回
              </button>
            </div>
          </>
        )
      ) : (
        <p>
          {r.reviewer} · {r.reason || status(r.state)}
        </p>
      )}
    </>
  );
}
export function AdminReviews({ c }: R) {
  const [tab, set] = useState(0),
    [rows, save] = useState<R[]>([]);
  async function load() {
    save(await c.api("/admin/skill-reviews"));
  }
  useEffect(() => {
    load().catch((e) => c.error(e.message));
  }, []);
  const pending = rows.filter((r) => r.state === "pending");
  return (
    <>
      <div className="heading">
        <h1>平台审批记录</h1>
        <button onClick={() => c.run(load)}>刷新队列</button>
      </div>
      <Tabs
        items={["待审批 " + pending.length, "已处理", "资源市场"]}
        value={tab}
        onChange={set}
      />
      {tab === 2 ? (
        <Catalog c={c} admin />
      ) : (
        <Shelf
          key={tab}
          rows={tab ? rows.filter((r) => r.state !== "pending") : pending}
          empty="暂无审批记录"
          render={(r: R) => <Decision r={r} c={c} load={load} />}
        />
      )}
    </>
  );
}
function Listing({ s, c, m, admin, load }: R) {
  const v = s.versions[0],
    w = s.wiki[0],
    old = m?.bindings.find((x: R) => x.skill_id === s.id && x.active);
  const [refs, set] = useState<string[]>([]),
    [text, edit] = useState(w.body),
    [msg, say] = useState("");
  const enabled = old?.version_id === v.id;
  function apply(enable: boolean) {
    c.run(async () => {
      await c.api(c.base + "/market/" + v.id + "/bind", {
        enable,
        refs,
        replace: old?.version_id || "",
      });
      await c.refresh();
      set([]);
      say(
        refs.length
          ? "已引入，请在跨项目复用中查看引用。"
          : "已启用，后续任务可使用。",
      );
    });
  }
  return (
    <>
      <div className="skillMeta">
        v{v.number} · 来自 {v.project} · {s.projects} 个关联项目
      </div>
      <h2>{s.title}</h2>
      <a href={"/?tab=space&skill=" + s.id}>
        进入技能空间 · 查看 Wiki 与 Raw →
      </a>
      <h3>演化历史 · {s.versions.length} 个版本</h3>
      <div className="versionRail">
        {s.versions.map((x: R, i: number) => (
          <details
            key={x.id}
            open={c.marketId === s.id && c.marketVersion ? x.id === c.marketVersion : i === 0}
          >
            <summary>
              <b>v{x.number}</b> {x.project}{" "}
              {old?.version_id === x.id && <em>项目正在使用</em>}
              <small>
                {x.published_at.slice(0, 10)} · 固定用例通过 {x.report.before} →{" "}
                {x.report.after}
                {x.validation?.fixed && " / " + x.validation.fixed.total}
              </small>
            </summary>
            <div className="deskFilters">
              {Object.entries(x.validation || {}).map(
                ([k, g]: [string, any]) =>
                  g.total > 0 ? (
                    <em key={k}>
                      {(
                        {
                          fixed: "固定用例",
                          repeat: "重复验证",
                          dynamic: "动态场景",
                        } as R
                      )[k] || k}{" "}
                      {g.passed}/{g.total}
                    </em>
                  ) : null,
              )}
            </div>
            {s.versions[i + 1] && (
              <details>
                <summary>对比 v{s.versions[i + 1].number} 正文</summary>
                <Delta before={s.versions[i + 1].body} after={x.body} />
              </details>
            )}
            {c.authorized &&
              old &&
              x.number < old.number &&
              m.bindings.some((b: R) => b.version_id === x.id) && (
                <button
                  onClick={() => {
                    if (
                      confirm(
                        "将本项目从 v" +
                          old.number +
                          " 回滚到 v" +
                          x.number +
                          "？仅影响后续工作，市场和历史任务保持不变。",
                      )
                    )
                      c.run(async () => {
                        await c.api(c.base + "/market/" + x.id + "/rollback", {
                          replace: old.version_id,
                        });
                        await c.refresh();
                        say("本项目已回滚到 v" + x.number);
                      });
                  }}
                >
                  回滚本项目至 v{x.number}
                </button>
              )}
            <p>
              发布时的 Skill Wiki r{x.revision} · {x.wiki}
            </p>
            <p>
              {x.feedback
                ? "关联 " +
                  x.feedback.tasks +
                  " 个实际测试任务，检查通过 " +
                  x.feedback.passed +
                  " 次，失败 " +
                  x.feedback.failed +
                  " 次。"
                : "暂无实际测试反馈。"}
            </p>
            {x.activity?.map((a: R) => (
              <div className="skillReview" key={a.project_id}>
                <strong>
                  {a.name} ·{" "}
                  {a.published
                    ? "发布项目"
                    : a.tasks.length
                      ? "已复用"
                      : "已关联"}
                </strong>
                {a.tasks.map((task: R) => (
                  <a
                    key={task.id}
                    href={`/?project=${a.project_id}&task=${task.id}`}
                  >
                    {task.title} · {task.evidence} 条 Raw 记录
                  </a>
                ))}
                {a.pages.map((p: R) => (
                  <a
                    key={p.id}
                    href={`/?project=${a.project_id}&tab=wiki&page=${p.id}`}
                  >
                    项目 Wiki · {p.title} r{p.revision}
                  </a>
                ))}
              </div>
            ))}
            {c.authorized &&
              x.id !== v.id &&
              x.available.map((kind: string) => (
                <button
                  key={kind}
                  disabled={
                    c.busy ||
                    m.refs.some(
                      (r: R) => r.version_id === x.id && r.kind === kind,
                    )
                  }
                  onClick={() =>
                    c.run(async () => {
                      await c.api(c.base + "/market/" + x.id + "/bind", {
                        enable: false,
                        refs: [kind],
                      });
                      await c.refresh();
                    })
                  }
                >
                  仅引用 v{x.number} 的{kindName(kind)}
                </button>
              ))}
            {i > 0 && (
              <details>
                <summary>查看该版正文</summary>
                <pre>{x.body}</pre>
              </details>
            )}
          </details>
        ))}
      </div>
      <h3>Skill Wiki · r{w.revision}</h3>
      <p className="whitespace-pre-wrap">{w.body}</p>
      {admin && (
        <details>
          <summary>修订 Skill Wiki</summary>
          <textarea value={text} onChange={(e) => edit(e.target.value)} />
          <button
            disabled={!text.trim() || text === w.body}
            onClick={() =>
              c.run(async () => {
                await c.api("/admin/skills/" + s.id + "/wiki", {
                  text,
                  revision: w.revision,
                });
                await load();
              })
            }
          >
            保存新修订
          </button>
        </details>
      )}
      <pre>{v.body}</pre>
      {c.authorized && (
        <div className="skillReview">
          <strong>
            {enabled
              ? "本项目已启用 v" + v.number
              : old
                ? "本项目使用 v" + old.number
                : "本项目尚未启用"}
          </strong>
          {v.available.length > 0 ? (
            <fieldset className="reviewOptions">
              <legend>是否参考 {v.project} 的工作经验？</legend>
              {v.available.map((k: string) => {
                const used = m.refs.some(
                  (x: R) => x.version_id === v.id && x.kind === k,
                );
                return (
                  <label key={k}>
                    <input
                      type="checkbox"
                      disabled={used}
                      checked={used || refs.includes(k)}
                      onChange={() => set(flip(refs, k))}
                    />
                    {kindName(k)} · {used ? "已引用" : "只读"}
                  </label>
                );
              })}
            </fieldset>
          ) : (
            <small>来源项目未提供可引用摘要</small>
          )}
          <div className="reviewDecisions">
            {!enabled && (
              <button className="primary" onClick={() => apply(true)}>
                {old ? "升级至" : "启用"} v{v.number}
                {refs.length ? " 并引用" : ""}
              </button>
            )}
            {!!refs.length && (
              <button onClick={() => apply(false)}>仅引入所选经验</button>
            )}
          </div>
          {msg}
        </div>
      )}
      <details>
        <summary>Skill Wiki 修订历史</summary>
        {s.wiki.map((x: R) => (
          <p key={x.revision}>
            r{x.revision} · {x.body}
          </p>
        ))}
      </details>
    </>
  );
}
function Catalog({ c, m, admin }: R) {
  const [rows, save] = useState<R[]>([]);
  async function load() {
    save(await c.api("/market/skills"));
  }
  useEffect(() => {
    load().catch((e) => c.error?.(e.message));
  }, []);
  return (
    <Shelf
      rows={rows}
      initial={c.marketId}
      empty="团队暂未发布技能"
      render={(s: R) => (
        <Listing key={s.wiki[0].revision} {...{ s, c, m, admin, load }} />
      )}
    />
  );
}
function ReferenceRule({ m, c }: R) {
  const d = m.decision;
  const active = m.refs.filter((r: R) => !r.revoked);
  const key = (r: R) => r.version_id + "." + r.kind;
  const [rule, setRule] = useState(d?.rule || "");
  const [selected, setSelected] = useState<string[]>(
    d?.valid ? d.sources.map(key) : [],
  );
  return (
    <div className="skillReview">
      <strong>
        本项目采用规则 {d && "· r" + d.revision + " · " + d.actor}
      </strong>
      {d &&
        (d.valid ? (
          <p>{d.rule}</p>
        ) : (
          <p role="alert">引用已移除或撤回，请重新确认采用规则。</p>
        ))}
      {c.authorized && (
        <details>
          <summary>{d ? "重新核对来源" : "核对多方口径并确认规则"}</summary>
          <fieldset className="reviewOptions">
            <legend>仅勾选的摘要会随市场检索返回。全部取消可独立处理。</legend>
            {active.map((r: R) => (
              <label key={key(r)}>
                <input
                  type="checkbox"
                  checked={selected.includes(key(r))}
                  onChange={() => setSelected(flip(selected, key(r)))}
                />
                {r.project} / {r.title} v{r.number} · {kindName(r.kind)}
              </label>
            ))}
          </fieldset>
          <textarea
            placeholder="说明冲突和最终采用的本地规则，勿复制受限正文"
            maxLength={2000}
            value={rule}
            onChange={(e) => setRule(e.target.value)}
          />
          <button
            disabled={c.busy || !rule.trim()}
            onClick={() =>
              c.run(async () => {
                const sources = active
                  .filter((r: R) => selected.includes(key(r)))
                  .map(({ version_id, kind }: R) => ({ version_id, kind }));
                await c.api(c.base + "/market/rule", {
                  sources,
                  rule,
                  confirmed: true,
                  revision: d?.revision || 0,
                });
                await c.refresh();
              })
            }
          >
            确认采用规则
          </button>
        </details>
      )}
    </div>
  );
}
export function References({ data, doc, c }: R) {
  const m = data.market;
  const [page, set] = useState("");
  if (!m) return null;
  const refs = m.refs.filter(
    (x: R) =>
      !doc ||
      m.citations.some(
        (z: R) =>
          z.page_id === doc.id &&
          z.revision === doc.revision &&
          z.version_id === x.version_id &&
          z.kind === x.kind,
      ),
  );
  if (!refs.length && (!c || !m.decision)) return null;
  const p = data.pages.find((x: R) => x.id === page);
  return (
    <section>
      <h2>引用知识区</h2>
      {c && (
        <ReferenceRule
          key={c.base + ":" + m.decision?.revision + ":" + m.decision?.valid}
          m={m}
          c={c}
        />
      )}
      {c?.authorized && (
        <select value={page} onChange={(e) => set(e.target.value)}>
          <option value="">选择要标注引用的本项目 Wiki</option>
          {data.pages.map((x: R) => (
            <option key={x.id} value={x.id}>
              {x.title} · r{x.revision}
            </option>
          ))}
        </select>
      )}
      {refs.map((x: R) => {
        const cited =
          p &&
          m.citations.some(
            (z: R) =>
              z.page_id === p.id &&
              z.revision === p.revision &&
              z.version_id === x.version_id &&
              z.kind === x.kind,
          );
        return (
          <div key={x.version_id + x.kind} className="skillReview">
            <strong>
              {x.project} / {x.title} v{x.number} · {kindName(x.kind)}
            </strong>
            {x.revoked ? (
              "来源已撤回"
            ) : (
              <>
                {x.text}
                {x.updated && <small>已有新版本，当前保留原引用。</small>}
                {p && c?.authorized && (
                  <button
                    disabled={cited}
                    onClick={() =>
                      c.run(async () => {
                        await c.api(
                          c.base + "/market/" + x.version_id + "/cite",
                          { kind: x.kind, page_id: p.id, revision: p.revision },
                        );
                        await c.refresh();
                      })
                    }
                  >
                    {cited ? "已标注" : "标注到所选页面"}
                  </button>
                )}
              </>
            )}
            {c?.authorized && (
              <button
                disabled={c.busy}
                onClick={() =>
                  c.run(async () => {
                    await c.api(c.base + "/market/drop", {
                      version_id: x.version_id,
                      kind: x.kind,
                    });
                    await c.refresh();
                  })
                }
              >
                移除本项目引用
              </button>
            )}
          </div>
        );
      })}
    </section>
  );
}
function Propose({ data, c }: R) {
  const [manual, set] = useState(false),
    [key, renew] = useState(() => crypto.randomUUID()),
    [msg, say] = useState("");
  return (
    <section>
      <details>
        <summary>从已确认的项目 Wiki 生成提案</summary>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const f = Object.fromEntries(new FormData(e.currentTarget)) as R;
            const cases = f.cases
              .split(/\r?\n/)
              .map((s: string) => s.trim())
              .filter(Boolean);
            c.run(async () => {
              const r = manual
                ? await c.api(c.base + "/skill-cycle", {
                    action: "draft",
                    title: f.title,
                    text: f.text,
                    task_id: f.task_id,
                    page_ids: [f.page],
                    cases,
                    reason: f.reason,
                  })
                : await c.api(c.base + "/market/propose", {
                    task_id: f.task_id,
                    cases,
                    consent: true,
                    request_id: key,
                  });
              say(
                manual
                  ? "已创建手工提案"
                  : "本批生成 " + r.ids.length + " 个提案",
              );
              renew(crypto.randomUUID());
              await c.refresh();
            });
          }}
        >
          <select name="task_id" required>
            <option value="">选择已完成的工作任务</option>
            {data.tasks
              .filter(
                (t: R) =>
                  t.status === "done" &&
                  (!t.task_kind || t.task_kind === "work"),
              )
              .map((t: R) => (
                <option key={t.id} value={t.id}>
                  {t.title}
                </option>
              ))}
          </select>
          <textarea
            required
            name="cases"
            placeholder="独立验证用例名，每行一项。更新时保留原用例顺序。"
          />
          <select
            value={Number(manual)}
            onChange={(e) => set(e.target.value === "1")}
          >
            <option value="0">Skill Proposer · 批量生成</option>
            <option value="1">手工提案</option>
          </select>
          {manual ? (
            <>
              <select name="page" required>
                <option value="">选择引用该任务证据的 Wiki</option>
                {data.pages.map((p: R) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
              <input
                name="title"
                placeholder="技能名，演化时沿用原名"
                required
              />
              <textarea name="text" placeholder="技能正文" required />
              <input required name="reason" placeholder="提案理由" />
            </>
          ) : (
            <fieldset className="reviewOptions">
              <label>
                <input type="checkbox" required />
                确认 Wiki 已审核，允许将任务证据、项目 Wiki
                和已启用技能发送给配置的模型，调用一次。
              </label>
            </fieldset>
          )}
          <button className="primary">
            {manual ? "保存提案" : "确认并生成提案"}
          </button>
          {msg}
        </form>
      </details>
      {data.market.notes?.map((x: R, i: number) => (
        <p key={i}>
          {x.title} · {x.decision === "keep" ? "保留当前版" : "暂缓"} ·{" "}
          {x.reason}
        </p>
      ))}
    </section>
  );
}
function Submit({ data, c, rows }: R) {
  const [ids, pick] = useState<string[]>(c.candidate ? [c.candidate] : []),
    [opts, set] = useState(data.reviewOptions),
    [msg, say] = useState(""),
    [batch] = useState(() => crypto.randomUUID());
  const selected = rows.filter((x: R) => ids.includes(x.id)),
    fresh = selected.filter((x: R) => !x.trial.report);
  const runs = fresh.reduce(
    (n: number, x: R) =>
      n +
      2 *
        (x.trial.cases.length * (opts.repeat ? 2 : 1) +
          (opts.dynamic ? opts.scenarios : 0)),
    0,
  );
  return (
    <>
      {c.authorized && <Propose {...{ data, c }} />}
      <section className="skillDoc">
        <h2>待提交 · {rows.length}</h2>
        {msg && <p role="status">{msg}</p>}
        {data.access.role !== "owner" ? (
          <p>由项目负责人提交到平台。</p>
        ) : !rows.length ? (
          <p>暂无待提交的提案。可以从已确认的 Wiki 生成。</p>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = Object.fromEntries(new FormData(e.currentTarget));
              c.run(async () => {
                const errors = [];
                for (const x of selected) {
                  try {
                    if (!x.trial.report)
                      await c.api(c.base + "/skills/" + x.id + "/validate", {
                        confirmed: true,
                        options: opts,
                      });
                    await c.api(c.base + "/market/submit/" + x.id, {
                      batch_id: batch,
                      wiki: f["wiki" + x.id],
                      project_wiki: f["project_wiki" + x.id],
                      raw: f["raw" + x.id],
                    });
                  } catch (e) {
                    errors.push(x.title + " · " + (e as Error).message);
                  }
                }
                say(
                  [
                    "已提交 " +
                      (selected.length - errors.length) +
                      " 项，请在已提交中跟踪",
                    ...errors,
                  ].join("。"),
                );
                await c.refresh();
              });
            }}
          >
            {rows.map((x: R) => (
              <div className="skillReview" key={x.id}>
                <fieldset className="reviewOptions">
                  <label>
                    <input
                      type="checkbox"
                      checked={ids.includes(x.id)}
                      onChange={() => pick(flip(ids, x.id))}
                    />
                    <strong>
                      {x.title} · {x.trial.baseline_id ? "演化" : "首次"} ·{" "}
                      {x.trial.report
                        ? "已有报告"
                        : x.trial.cases.length + " 项固定用例"}
                    </strong>
                  </label>
                </fieldset>
                {ids.includes(x.id) && (
                  <>
                    <pre>{x.trial.body}</pre>
                    <small>{x.trial.cases.join("、")}</small>
                    {x.trial.report && <Report r={x.trial.report} />}
                    <textarea
                      required
                      name={"wiki" + x.id}
                      placeholder="Skill Wiki · 对团队公开的用法与边界"
                      defaultValue={x.abstract}
                    />
                    <textarea
                      name={"project_wiki" + x.id}
                      placeholder="可选 · 授权团队引用的项目 Wiki 摘要，先脱敏"
                    />
                    <textarea
                      name={"raw" + x.id}
                      placeholder="可选 · 授权团队引用的 Raw 证据摘要，先脱敏"
                    />
                  </>
                )}
              </div>
            ))}
            {!!fresh.length && (
              <Options
                value={opts}
                change={set}
                available={data.dynamicAvailable}
                disabled={c.busy}
              />
            )}
            <p>
              基线和候选共运行 {runs} 次，调用评审模型{" "}
              {opts.agent ? fresh.length : 0} 次。已有报告直接复用。
            </p>
            <fieldset className="reviewOptions">
              <label>
                <input type="checkbox" required />
                已核对脱敏内容。允许管理员查看报告和所填摘要，批准后向团队公开项目名、技能正文、Skill
                Wiki、用例名和结果，并允许引用所填摘要。
              </label>
            </fieldset>
            <button
              className="primary"
              disabled={
                !selected.length ||
                (!!fresh.length && opts.dynamic && !data.dynamicAvailable)
              }
            >
              确认验证并提交 {selected.length} 项
            </button>
          </form>
        )}
      </section>
    </>
  );
}
export function SkillHub({ children, data, c }: R) {
  const [tab, set] = useState(c.submit ? 1 : 0),
    m = data.market;
  if (c.catalog) return <Catalog {...{ c, m }} />;
  if (!m) return children;
  const rows = data.candidates.filter(
    (x: R) =>
      x.trial &&
      ["proposed", "reviewing"].includes(x.status) &&
      !m.submissions.some((s: R) => s.candidate_id === x.id),
  );
  return (
    <>
      <Tabs
        items={["项目技能", "待提交 " + rows.length, "已提交"]}
        value={tab}
        onChange={set}
      />
      {tab === 0 ? (
        children
      ) : tab === 1 ? (
        <Submit {...{ data, c, rows }} />
      ) : (
        <section>
          <div className="heading">
            <h2>提交记录</h2>
            <button onClick={() => c.run(c.refresh)}>刷新状态</button>
          </div>
          {!m.submissions.length && <p>暂无提交记录</p>}
          {m.submissions.map((s: R) => {
            const x = data.candidates.find((r: R) => r.id === s.candidate_id);
            return (
              <details key={s.candidate_id}>
                <summary>
                  {x?.title} · {status(s.state)} {s.number && "v" + s.number}
                </summary>
                <p>
                  {s.reviewer} {s.reason}
                </p>
                {x?.trial?.report && <Report r={x.trial.report} />}
                {s.number && data.access.role === "owner" && (
                  <button
                    disabled={!!s.revoked}
                    onClick={() => {
                      if (
                        confirm(
                          "撤回后所有引用项目将无法继续查看摘要，已发布技能仍可使用。",
                        )
                      )
                        c.run(async () => {
                          await c.api(
                            c.base + "/market/" + s.version_id + "/revoke",
                            {},
                          );
                          await c.refresh();
                        });
                    }}
                  >
                    {s.revoked ? "已撤回摘要" : "撤回共享摘要"}
                  </button>
                )}
              </details>
            );
          })}
        </section>
      )}
    </>
  );
}
