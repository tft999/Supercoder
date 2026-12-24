import { useEffect, useState } from "react";
import {
  ArrowRight,
  ChevronRight,
  RefreshCw,
  ListChecks,
  Search,
} from "lucide-react";
import { api, type Row } from "./deskApi";
import { CapabilityDetail } from "./TeamSkills";
import "./qualityCenter.css";

const labels: Record<string, string> = {
  accept: "证据通过",
  reject: "建议退回",
  defer: "待补证",
};
const states: Record<string, string> = {
  assigned: "待处理",
  review: "待复核",
  done: "已完成",
  cancelled: "已取消",
};
const health: Record<string, string> = {
  passed: "内容通过",
  failed: "内容未通过",
  pending: "待检查",
  unconfigured: "无契约",
  outdated: "需重查",
  changed: "内容变化",
};
const active = (task: Row) => ["assigned", "review"].includes(task.state);
const recheck = (report: Row) =>
  report.recheck?.length > 0 || ["outdated", "changed"].includes(report.health);
function matches(s: Row, key: string) {
  return [s.live, s.draft].some(
    (r) =>
      r &&
      (key === "all" ||
        (key === "retest"
          ? recheck(r)
          : key === "regressed"
            ? r.outcome === "regressed"
            : r.advice === key)),
  );
}

function Analysis({ path, lead }: { path: string; lead: boolean }) {
  const [data, set] = useState<Row>();
  const [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    api(path)
      .then((d) => {
        if (live) set(d);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [path]);
  if (!data)
    return (
      <p role={error ? "alert" : "status"}>{error || "正在核对历史版本…"}</p>
    );
  const mixed =
    new Set(data.trend.map((r: Row) => r.suite).filter(Boolean)).size > 1;
  return (
    <div className="qc-analysis">
      <div>
        <h4>版本趋势 · 最近六版</h4>
        {data.trend.map((r: Row) => (
          <div className="qc-trend" key={r.version}>
            <b>v{r.version}</b>
            <span className="qc-track">
              <i
                style={{
                  width: r.total ? (100 * r.score) / r.total + "%" : "0%",
                }}
              />
            </span>
            <span>
              {r.total
                ? r.score + " / " + r.total
                : r.recheck.length
                  ? "需复测"
                  : "无成绩"}
            </span>
            <span>
              {health[r.health]}
              {r.errors > 0 ? " · 错误 " + r.errors : ""}
            </span>
          </div>
        ))}
        <small>
          {mixed
            ? "测试集或环境不同，各版成绩不宜直接比较。"
            : "横条表示任务通过比例。无有效证据的版本不计成绩。"}
        </small>
      </div>
      {lead && (
        <div>
          <h4>依赖影响 · 本空间</h4>
          {data.source && <p>派生模板 · {data.source.release || "不可用"}</p>}
          {data.paths.length === 0 && (
            <p>当前没有已发布助手固定引用此 Skill。</p>
          )}
          {data.paths.map((p: Row, i: number) => (
            <div key={i} className="qc-path">
              <span>Skill v{p.pinned}</span>
              <ArrowRight size={14} />
              <span>
                {p.agent} v{p.version}
              </span>
              {p.project && (
                <>
                  <ArrowRight size={14} />
                  <span>
                    {p.project}
                    {p.phase && " · " + p.phase}
                  </span>
                </>
              )}
            </div>
          ))}
          <small>推荐关系不代表已执行。固定版本不会随发布自动升级。</small>
        </div>
      )}
    </div>
  );
}

type Save = (key: string, body: Row) => void;
function Owners({
  names,
  value,
  onChange,
}: {
  names: string[];
  value: string;
  onChange: (s: string) => void;
}) {
  return (
    <select
      aria-label="任务负责人"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">选择成员</option>
      {names.map((n) => (
        <option key={n}>{n}</option>
      ))}
    </select>
  );
}

function Assignment({
  skill,
  names,
  save,
  busy,
}: {
  skill: Row;
  names: string[];
  save: Save;
  busy: boolean;
}) {
  const [owner, setOwner] = useState(
    names.includes(skill.maintainer) ? skill.maintainer : "",
  );
  const [note, setNote] = useState("");
  return (
    <div className="qc-form">
      <b>指派 v{skill.version}</b>
      <Owners names={names} value={owner} onChange={setOwner} />
      <input
        aria-label="治理任务说明"
        placeholder="说明待核查的问题和交付结果"
        value={note}
        maxLength={400}
        onChange={(e) => setNote(e.target.value)}
      />
      <button
        className="solid"
        disabled={!owner || !note.trim() || busy}
        onClick={() =>
          save("", {
            skill: skill.id,
            version: skill.version,
            assignee: owner,
            note,
          })
        }
      >
        确认指派
      </button>
      <small>任务仅绑定此发布版，不授予维护或审批权限。</small>
    </div>
  );
}

function Task({
  inspect,
  t,
  data,
  user,
  save,
  busy,
}: {
  inspect: (id: string, version: number) => void;
  t: Row;
  data: Row;
  user: string;
  save: Save;
  busy: boolean;
}) {
  const [response, setResponse] = useState("");
  const [owner, setOwner] = useState("");
  function step(action: string, fields: Row = {}) {
    save("/" + t.id, { revision: t.revision, action, ...fields });
  }
  return (
    <article className="qc-item">
      <div className="qc-line">
        <button
          className="qc-name"
          disabled={busy}
          onClick={() => inspect(t.skill, t.version)}
        >
          {t.name} · v{t.version} <ChevronRight size={15} />
        </button>
        {t.version !== t.current && <small>当前 v{t.current}</small>}
        <span className="qc-tag" data-status={t.state}>
          {states[t.state]}
        </span>
        <span>{t.assignee || "待重新指派"}</span>
        <small>
          {t.actor} · {t.updated}
        </small>
      </div>
      <p>{t.note}</p>
      {t.response && <p>处理结果 · {t.response}</p>}
      {t.state === "assigned" && t.assignee === user && (
        <div className="qc-form">
          <input
            aria-label="处理结果"
            maxLength={400}
            value={response}
            onChange={(e) => setResponse(e.target.value)}
            placeholder="填写处理结果和验证依据"
          />
          <button
            disabled={busy || !response.trim()}
            className="solid"
            onClick={() => step("submit", { response })}
          >
            提交复核
          </button>
        </div>
      )}
      {active(t) && data.lead && (
        <div className="qc-form">
          {t.state === "review" && (
            <>
              <button
                disabled={busy}
                className="solid"
                onClick={() => step("complete")}
              >
                确认完成
              </button>
              <button
                disabled={busy || !t.assignee}
                onClick={() => step("return")}
              >
                退回处理
              </button>
            </>
          )}
          <Owners names={data.members} value={owner} onChange={setOwner} />
          <button
            disabled={busy || !owner || owner === t.assignee}
            onClick={() => step("reassign", { assignee: owner })}
          >
            转派
          </button>
          <button
            disabled={busy}
            onClick={() => {
              if (confirm("取消这项治理任务？")) step("cancel");
            }}
          >
            取消任务
          </button>
        </div>
      )}
    </article>
  );
}

export function QualityCenter({
  taskId,
  space,
  user,
  refresh,
}: {
  taskId?: string;
  space: Row;
  user: string;
  refresh: () => void;
}) {
  const base = "/spaces/" + space.id + "/quality-center";
  const [data, set] = useState<Row>();
  const [version, reload] = useState(0);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const [filter, pick] = useState(
    !taskId && space.role === "lead" ? "all" : "tasks",
  );
  const [selected, select] = useState(taskId);
  const [focusVersion, focus] = useState<number>();
  const [q, search] = useState("");
  const [expanded, expand] = useState("");
  const [detail, open] = useState<Row>();
  const [closed, showClosed] = useState(false);
  const [notice, notify] = useState("");
  function reset() {
    expand("");
    open(undefined);
    reload((n) => n + 1);
  }
  useEffect(() => {
    let live = true;
    wait(true);
    fail("");
    api(base)
      .then((d) => {
        if (live) set(d);
      })
      .catch((e) => {
        if (live) {
          fail(e.message);
          set(undefined);
        }
      })
      .finally(() => {
        if (live) wait(false);
      });
    return () => {
      live = false;
    };
  }, [base, version]);
  async function save(key: string, body: Row) {
    wait(true);
    fail("");
    notify("");
    try {
      await api(base + "/tasks" + key, body);
      notify(key ? "任务状态已更新，评估结论保持独立。" : "治理任务已指派。");
      pick("tasks");
      search("");
      showClosed(["complete", "cancel"].includes(body.action));
      reset();
    } catch (e: any) {
      fail(e.message);
      wait(false);
      if ([403, 404].includes(e.status)) set(undefined);
    }
  }
  async function inspect(id: string, target?: number) {
    focus(target);
    wait(true);
    fail("");
    try {
      const item = await api("/skills?team=" + space.id + "&sid=" + id);
      if (
        target &&
        (item.blocked ||
          !item.version ||
          !item.versions?.some((v: Row) => v.version === target))
      ) {
        fail("该任务对应的版本已不可用，请刷新质量中心。");
        return;
      }
      open(item);
    } catch (e: any) {
      fail(e.message);
      if ([403, 404].includes(e.status)) set(undefined);
    } finally {
      wait(false);
    }
  }
  const skills: Row[] = data?.skills || [],
    tasks: Row[] = data?.tasks || [];
  const panels = [
    ["all", data?.lead ? "发布与待审" : "我维护的"],
    ["retest", "需要复测"],
    ["defer", "待补证"],
    ["regressed", "发现退化"],
    ["reject", "建议退回"],
    ["tasks", "未结任务"],
  ];
  const query = q.trim().toLowerCase();
  const list = skills.filter(
    (s) =>
      matches(s, filter) &&
      (s.name + " " + s.maintainer).toLowerCase().includes(query),
  );
  const queue = tasks.filter(
    (t) =>
      (selected ? t.id === selected : active(t) !== closed) &&
      (t.name + " " + t.assignee + " " + t.note).toLowerCase().includes(query),
  );
  return (
    <section className="qc" aria-label="资源质量中心">
      <header className="qc-line">
        <h2>
          <ListChecks size={22} />
          资源质量中心
        </h2>
        <button
          disabled={busy}
          onClick={() => {
            notify("");
            reset();
          }}
        >
          <RefreshCw size={15} />
          刷新
        </button>
      </header>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data && !error && <p>正在核对空间资源…</p>}
      {data && (
        <>
          <div className="qc-stats">
            {panels.map(([key, name]) => (
              <button
                key={key}
                aria-pressed={filter === key}
                onClick={() => {
                  pick(key);
                  select(undefined);
                  expand("");
                  search("");
                  showClosed(false);
                  notify("");
                }}
              >
                <span>{name}</span>
                <b>
                  {key === "tasks"
                    ? tasks.filter(active).length
                    : skills.filter((s) => matches(s, key)).length}
                </b>
              </button>
            ))}
          </div>
          <div className="qc-line qc-tools">
            <label>
              <Search size={16} />
              <input
                aria-label="搜索质量中心"
                value={q}
                onChange={(e) => search(e.target.value)}
                placeholder={
                  filter === "tasks"
                    ? "搜索任务、Skill 或处理人"
                    : "搜索 Skill 或维护人"
                }
              />
            </label>
            {filter === "tasks" && selected ? (
              <button
                onClick={() => {
                  select(undefined);
                  search("");
                  showClosed(false);
                }}
              >
                查看全部未结任务
              </button>
            ) : filter === "tasks" ? (
              <div>
                <button
                  aria-pressed={!closed}
                  onClick={() => showClosed(false)}
                >
                  处理中
                </button>
                <button aria-pressed={closed} onClick={() => showClosed(true)}>
                  已结束
                </button>
              </div>
            ) : (
              <small>
                按 Skill 去重，发布版和待审修订分别判定，各类风险可能重叠。
              </small>
            )}
          </div>
          {filter === "tasks" ? (
            <>
              {queue.map((t) => (
                <Task
                  key={t.id + "-" + t.revision}
                  t={t}
                  inspect={inspect}
                  {...{ data, user, save, busy }}
                />
              ))}
              {!queue.length && (
                <p className="qc-empty">
                  {selected && !query
                    ? "此任务已不可见或已转派。"
                    : "没有符合条件的治理任务。"}
                </p>
              )}
            </>
          ) : (
            <>
              {list.map((s) => {
                const assigned = tasks.some(
                  (t) =>
                    active(t) && t.skill === s.id && t.version === s.version,
                );
                const opened = expanded === s.id;
                return (
                  <article key={s.id} className="qc-item">
                    <div className="qc-line">
                      <button
                        className="qc-name"
                        disabled={busy}
                        onClick={() => inspect(s.id)}
                      >
                        {s.name}
                        <ChevronRight size={15} />
                      </button>
                      <small>维护人 · {s.maintainer || "未指定"}</small>
                      {assigned && <span>任务处理中</span>}
                      {s.version > 0 && (
                        <button
                          aria-expanded={opened}
                          onClick={() => expand(opened ? "" : s.id)}
                        >
                          {opened ? "收起" : "趋势与治理"}
                        </button>
                      )}
                    </div>
                    {[s.live, s.draft].map(
                      (r, i) =>
                        r && (
                          <div className="qc-risk" key={i}>
                            <b>
                              {i ? "待审 r" + s.revision : "发布 v" + s.version}
                            </b>
                            <span className="qc-tag" data-status={r.advice}>
                              {labels[r.advice]}
                            </span>
                            {r.outcome === "regressed" && (
                              <strong>发现退化</strong>
                            )}
                            {recheck(r) && <strong>需复测</strong>}
                            <span>{r.reasons.join(" · ")}</span>
                          </div>
                        ),
                    )}
                    {opened && (
                      <>
                        <Analysis path={base + "/" + s.id} lead={data.lead} />
                        {data.lead && !assigned && (
                          <Assignment
                            skill={s}
                            names={data.members}
                            {...{ save, busy }}
                          />
                        )}
                      </>
                    )}
                  </article>
                );
              })}
              {!list.length && (
                <p className="qc-empty">没有符合条件的 Skill。</p>
              )}
            </>
          )}
        </>
      )}
      {detail && (
        <CapabilityDetail
          detail={detail}
          focusVersion={focusVersion}
          space={space}
          close={reset}
          refresh={() => {
            reset();
            refresh();
          }}
        />
      )}
    </section>
  );
}
