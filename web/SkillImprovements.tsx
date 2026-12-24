import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";
import "./skillImprovements.css";

const states: Record<string, string> = {
  open: "待修订",
  verify: "待核验",
  ready: "待审批",
  review: "待复核",
  done: "已复核",
  cancelled: "已取消",
};
const actions: Record<string, string> = {
  create: "提出改进",
  bind: "关联修订",
  verify: "回归核验",
  publish: "团队发布",
  review: "发布复核",
  invalidate: "修订已失效",
  reopen: "重新打开",
  cancel: "取消提案",
};

function History({ item }: { item: Row }) {
  return (
    <div className="imp-log">
      {item.history.map(({ action, revision, actor, created, data }: Row) => (
        <div key={revision}>
          <strong>
            {actions[action]} {data.revision && "r" + data.revision}{" "}
            {data.version && "v" + data.version}{" "}
            {data.passed === true
              ? " · 通过"
              : data.passed === false
                ? " · 未通过"
                : ""}
          </strong>
          <small>
            {actor}　{created}
          </small>
          {data.output && <div>实际输出　{data.output}</div>}
          {data.note && <div>{data.note}</div>}
          {data.snapshot && (
            <details>
              <summary>修订快照</summary>
              <pre>
                {data.snapshot.content}
                {"\n"}
                {JSON.stringify(data.snapshot.files, null, 2)}
              </pre>
            </details>
          )}
          {data.report && (
            <details>
              <summary>核验时的质量依据</summary>
              <pre>{JSON.stringify(data.report, null, 2)}</pre>
            </details>
          )}
        </div>
      ))}
    </div>
  );
}

export function SkillImprovements({
  detail: d,
  historyOnly = false,
  onChange,
  choose,
  edit,
}: {
  detail: Row;
  historyOnly?: boolean;
  onChange: (links: Row[]) => void;
  choose: (tab: string) => void;
  edit: (title: string) => void;
}) {
  const path = "/skills/" + d.id + "/improvements";
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false),
    [creating, show] = useState(false),
    [sample, pick] = useState("");
  async function load() {
    const next = await api(path);
    if (next.revision !== d.revision)
      throw new Error("修订已变化，请重新打开 Skill 详情");
    set(next);
    onChange(
      next.proposals.filter((p: Row) => ["verify", "ready"].includes(p.state)),
    );
  }
  useEffect(() => {
    load().catch((e) => fail(e.message));
  }, [path]);
  async function save(body: Row, p?: Row) {
    wait(true);
    fail("");
    try {
      await api(path + (p ? "/" + p.id : ""), {
        ...body,
        revision: p ? p.revision : d.revision,
        ...(p ? { skill_revision: d.revision } : {}),
      });
      show(false);
      pick("");
      await load();
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  if (!data) return <p role="status">{error || "加载提案…"}</p>;
  const { lead, proposals, examples } = data;
  const selected = examples[Number(sample)];
  const source = (key: string, id: string) =>
    data[key].find((r: Row) => r.id === id);
  if (historyOnly && !proposals.length) return null;
  return (
    <section className="imp-panel">
      <div className="imp-head">
        <strong>
          {historyOnly ? "演化历史" : "改进提案"} · {proposals.length}
        </strong>
        {!historyOnly && (
          <button className="outline" onClick={() => show(!creating)}>
            {creating ? "收起" : "新建改进提案"}
          </button>
        )}
      </div>
      {error && <div role="alert">{error}</div>}
      {creating && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const { title, feedback, task, ...test } = Object.fromEntries(
              new FormData(e.currentTarget),
            );
            const { dataset, dataset_revision, index } = selected || {};
            void save({
              title,
              feedback,
              task,
              ...(sample === "new"
                ? { case: test }
                : { dataset, dataset_revision, index }),
            });
          }}
        >
          <input
            required
            name="title"
            aria-label="改进目标"
            maxLength={180}
            placeholder="改进目标"
          />
          {["feedback", "tasks"].map((k) => (
            <select
              key={k}
              name={k === "tasks" ? "task" : k}
              aria-label={k === "tasks" ? "治理任务" : "反馈"}
            >
              <option value="">
                关联 v{data.current} {k === "tasks" ? "治理任务" : "反馈"}
                （可选）
              </option>
              {data[k]
                .filter((r: Row) => r.version === data.current)
                .map((r: Row) => (
                  <option key={r.id} value={r.id}>
                    {r.note}
                  </option>
                ))}
            </select>
          ))}
          <select
            required
            aria-label="回归用例"
            value={sample}
            onChange={(e) => pick(e.target.value)}
          >
            <option value="">选择固定回归用例</option>
            {examples.map((r: Row, i: number) => (
              <option key={i} value={i}>
                {r.name} r{r.dataset_revision} · {r.case.name}
              </option>
            ))}
            {lead && <option value="new">新增固定用例并保存为评测集</option>}
          </select>
          {sample === "new" ? (
            <>
              <input
                name="name"
                placeholder="用例名称"
                required
                maxLength={100}
              />
              <textarea name="input" placeholder="输入场景" required />
              <select name="rule" aria-label="判定方式">
                <option value="equals">完全一致</option>
                <option value="contains">包含</option>
              </select>
              <textarea name="expected" placeholder="预期输出" required />
            </>
          ) : sample ? (
            <div>
              {selected.case.input} → {selected.case.expected}
            </div>
          ) : (
            !lead &&
            !examples.length && <small>请负责人先关联固定评测用例。</small>
          )}
          <button className="solid" disabled={busy}>
            创建提案
          </button>
        </form>
      )}
      {!proposals.length && !creating && (
        <p>
          从当前版本的使用反馈或治理任务出发，选定一个固定用例，验证修订并在发布后复核。
        </p>
      )}
      {proposals.map((p: Row) => {
        const { state, sample: s } = p,
          check = ["verify", "ready"].includes(state),
          review = state === "review",
          finished = ["done", "cancelled"].includes(state);
        const f = source("feedback", p.feedback),
          task = source("tasks", p.task);
        return (
          <article key={p.id + ":" + p.revision}>
            <div className="imp-head">
              <strong>{p.title}</strong>
              <b>{states[state]}</b>
            </div>
            <small>
              基线 v{p.baseline}
              {p.candidate && "　→　修订 r" + p.candidate}
              {p.released && "　→　发布 v" + p.released}
            </small>
            {f && (
              <div>
                使用反馈 · v{f.version}　{f.note}
              </div>
            )}
            {task && (
              <div>
                治理任务 · v{task.version}　{task.note}
              </div>
            )}
            <div className="imp-case">
              <strong>固定用例 · {s.case.name}</strong>
              <small>
                {s.name} r{s.dataset_revision}
              </small>
              <div>输入　{s.case.input}</div>
              <div>
                预期　{s.case.rule === "equals" ? "完全一致" : "包含"}「
                {s.case.expected}」
              </div>
            </div>
            {historyOnly ? (
              <History item={p} />
            ) : (
              <>
                {state === "open" &&
                  p.history.at(-1)?.data.passed === false && (
                    <strong>
                      发布复核未通过，需重新修订。上次的输出与结论已保留在演化历史中。
                    </strong>
                  )}
                {state === "open" &&
                  (data.can_bind ? (
                    <button
                      disabled={busy}
                      className="solid"
                      onClick={() => save({ action: "bind" }, p)}
                    >
                      关联待审修订 r{d.revision}
                    </button>
                  ) : (
                    <div>
                      提交修订后，回到这里关联待审内容。
                      {!d.draft && d.editable && d.state === "idle" && (
                        <button
                          className="outline"
                          onClick={() => edit(p.title)}
                        >
                          按提案修订
                        </button>
                      )}
                    </div>
                  ))}
                {state === "ready" && (
                  <button className="outline" onClick={() => choose("draft")}>
                    查看待审修订
                  </button>
                )}
                {((check && data.can_bind) || lead) && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const action = (
                        e.nativeEvent as SubmitEvent
                      ).submitter?.getAttribute("value");
                      const { output, note } = Object.fromEntries(
                        new FormData(e.currentTarget),
                      );
                      if (action === "cancel" || action === "reopen") {
                        if (!String(note || "").trim()) {
                          fail("请填写操作原因");
                          return;
                        }
                      }
                      void save(
                        {
                          action,
                          note,
                          output:
                            action === "verify" || action === "review"
                              ? output
                              : undefined,
                        },
                        p,
                      );
                    }}
                  >
                    {((check && data.can_bind) || (review && lead)) && (
                      <>
                        <label>
                          手动录入
                          {review
                            ? "发布版 v" + p.released
                            : "修订 r" + p.candidate}{" "}
                          的实际输出，按固定用例判定
                          <textarea name="output" required maxLength={5000} />
                        </label>
                        {p.history.at(-1)?.data.passed === false && (
                          <strong>未通过，请检查输出或修订内容。</strong>
                        )}
                      </>
                    )}
                    {lead && (
                      <input
                        name="note"
                        placeholder={
                          review
                            ? "复核结论（必填）"
                            : "操作说明（取消或重开时必填）"
                        }
                        required={review}
                        maxLength={600}
                      />
                    )}
                    <div>
                      {check && data.can_bind && (
                        <button
                          disabled={busy}
                          className="solid"
                          value="verify"
                        >
                          核验修订
                        </button>
                      )}
                      {review && lead && (
                        <button
                          disabled={busy}
                          className="solid"
                          value="review"
                        >
                          确认复核
                        </button>
                      )}
                      {lead && (
                        <button
                          className="outline"
                          formNoValidate
                          disabled={busy}
                          value={finished || review ? "reopen" : "cancel"}
                        >
                          {finished || review ? "重新打开" : "取消提案"}
                        </button>
                      )}
                    </div>
                  </form>
                )}
                <details open={finished || review}>
                  <summary>演化历史 · {p.history.length}</summary>
                  <History item={p} />
                </details>
              </>
            )}
          </article>
        );
      })}
    </section>
  );
}
