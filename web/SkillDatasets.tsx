import { DatasetBatch } from "./DatasetBatch";
import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronRight,
  Database,
  Download,
  Plus,
  Search,
  Upload,
} from "lucide-react";
import { api, type Row } from "./deskApi";
import { SkillTrials } from "./SkillTrials";
import "./skillDatasets.css";

type Sample = {
  name: string;
  input: string;
  expected: string;
  split: "fixed" | "holdout";
  rule: "equals" | "contains" | "verifier";
};
const rules = {
  equals: "完全一致",
  contains: "包含预期文本",
  verifier: "验证器判定",
};
const blank = (): Sample => ({
  name: "",
  input: "",
  expected: "",
  split: "fixed",
  rule: "equals",
});
const example = {
  name: "交付检查",
  description: "检查风险和回滚说明",
  cases: [
    {
      ...blank(),
      name: "缺少回滚步骤",
      input: "发布说明只写了新功能，检查缺失项。",
      expected: "回滚",
      rule: "contains",
    },
  ],
};
function download(data: Row) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob(
      [
        JSON.stringify(
          { name: data.name, description: data.description, cases: data.cases },
          null,
          2,
        ),
      ],
      { type: "application/json" },
    ),
  );
  a.download =
    data.name + (data.revision ? "-v" + data.revision : "") + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function Editor({
  initial,
  skills,
  busy,
  submit,
  cancel,
}: {
  initial: Row;
  skills: Row[];
  busy: boolean;
  submit: (body: Row) => void;
  cancel: () => void;
}) {
  const [d, set] = useState<Row>(initial);
  const cases: Sample[] = d.cases;
  const incomplete = cases.findIndex(
    (c) => !c.name.trim() || !c.input.trim() || !c.expected.trim(),
  );
  const duplicate = cases.findIndex((c, i) =>
    cases
      .slice(0, i)
      .some(
        (prev) =>
          prev.name.trim().toLowerCase() === c.name.trim().toLowerCase() ||
          prev.input.trim().toLowerCase() === c.input.trim().toLowerCase(),
      ),
  );
  const hint = !d.name.trim()
    ? "请填写评测集名称"
    : incomplete >= 0
      ? "请补全用例 " + (incomplete + 1) + " 的名称、输入和预期输出"
      : duplicate >= 0
        ? "用例 " + (duplicate + 1) + " 的名称或输入与前面重复"
        : !cases.some((c) => c.split === "fixed")
          ? "至少保留一个固定用例"
          : d.skills.length > 50
            ? "最多关联 50 个 Skill"
            : "";
  function patch(fields: Row) {
    set({ ...d, ...fields });
  }
  function change(i: number, fields: Partial<Sample>) {
    patch({
      cases: cases.map((item, j) => (i === j ? { ...item, ...fields } : item)),
    });
  }
  return (
    <div className="ds-edit">
      <div className="ds-bar">
        <h3>{d.id ? "编辑评测集 · v" + d.revision : "新建评测集"}</h3>
        <button type="button" onClick={cancel} disabled={busy}>
          取消
        </button>
      </div>
      <label>
        名称
        <input
          aria-label="评测集名称"
          maxLength={80}
          value={d.name}
          onChange={(e) => patch({ name: e.target.value })}
          placeholder="例如，交付说明完整性"
        />
      </label>
      <label>
        用途与适用范围
        <input
          maxLength={500}
          value={d.description}
          onChange={(e) => patch({ description: e.target.value })}
          placeholder="说明要验证的能力、场景和边界"
        />
      </label>
      <details open={skills.length <= 5}>
        <summary>关联 Skill · 已选 {d.skills.length} 项</summary>
        <div className="ds-links">
          {skills.map((s) => (
            <label key={s.id}>
              <input
                type="checkbox"
                checked={d.skills.includes(s.id)}
                onChange={(e) =>
                  patch({
                    skills: e.target.checked
                      ? [...d.skills, s.id]
                      : d.skills.filter((x: string) => x !== s.id),
                  })
                }
              />
              {s.name}
            </label>
          ))}
          {!skills.length && (
            <small>空间内暂无已发布 Skill，可以先保存用例。</small>
          )}
        </div>
      </details>
      <p>
        至少保留一个固定用例。固定用例对空间负责人和普通成员可见，留出用例仅负责人可见。请勿录入敏感数据。
      </p>
      {cases.map((r, i) => (
        <div key={i} className="ds-case">
          <div className="ds-bar">
            <strong>用例 {i + 1}</strong>
            <select
              aria-label={"用例分组 " + (i + 1)}
              value={r.split}
              onChange={(e) =>
                change(i, { split: e.target.value as Sample["split"] })
              }
            >
              <option value="fixed">固定集</option>
              <option value="holdout">留出集</option>
            </select>
            <button
              type="button"
              disabled={cases.length === 1}
              onClick={() => patch({ cases: cases.filter((_, j) => j !== i) })}
            >
              移除
            </button>
          </div>
          <input
            aria-label={"用例名称 " + (i + 1)}
            maxLength={100}
            value={r.name}
            onChange={(e) => change(i, { name: e.target.value })}
            placeholder="用例名称"
          />
          <div className="ds-grid">
            <label>
              输入材料
              <textarea
                rows={3}
                maxLength={5000}
                value={r.input}
                onChange={(e) => change(i, { input: e.target.value })}
              />
            </label>
            <label>
              预期输出
              <textarea
                rows={3}
                maxLength={5000}
                value={r.expected}
                onChange={(e) => change(i, { expected: e.target.value })}
              />
            </label>
          </div>
          <label>
            判定规则{" "}
            <select
              aria-label={"判定规则 " + (i + 1)}
              value={r.rule}
              onChange={(e) =>
                change(i, { rule: e.target.value as Sample["rule"] })
              }
            >
              <option value="equals">完全一致</option>
              <option value="contains">包含预期文本</option>
            </select>
          </label>
        </div>
      ))}
      <div className="ds-bar ds-actions">
        <button
          type="button"
          disabled={busy || cases.length >= 100}
          onClick={() => patch({ cases: [...cases, blank()] })}
        >
          <Plus size={16} />
          添加用例
        </button>
        <small aria-live="polite">
          {hint ||
            cases.length + " 个用例 · 已关联 " + d.skills.length + " 个 Skill"}
        </small>
        <button
          className="solid"
          type="button"
          disabled={busy || !!hint}
          onClick={() => submit(d)}
        >
          保存为 v{d.revision + 1}
        </button>
      </div>
    </div>
  );
}

function Samples({
  data,
  outputs,
  write,
  run,
}: {
  data: Row;
  outputs?: string[];
  write?: (i: number, text: string) => void;
  run?: Row;
}) {
  return (
    <div>
      {data.cases.map((r: Sample, i: number) => (
        <details className="ds-case" key={i} open={!!write || !!run || i === 0}>
          <summary>
            <span>{r.split === "fixed" ? "固定" : "留出"}</span> {r.name}{" "}
            {run && (
              <b className={run.passed[i] ? "ds-ok" : "ds-no"}>
                {run.passed[i] ? "通过" : "未通过"}
              </b>
            )}
          </summary>
          <div className="ds-grid">
            <div>
              <small>输入材料</small>
              <pre>{r.input}</pre>
            </div>
            <div>
              <small>预期输出 · {rules[r.rule]}</small>
              <pre>{r.expected}</pre>
            </div>
          </div>
          {write && (
            <label>
              实际输出
              <textarea
                rows={2}
                value={outputs?.[i] || ""}
                maxLength={5000}
                onChange={(e) => write(i, e.target.value)}
              />
            </label>
          )}
          {run && (
            <>
              <small>实际输出</small>
              <pre>{run.outputs[i]}</pre>
            </>
          )}
        </details>
      ))}
      {data.cases.length < data.fixed + data.holdout && (
        <p>
          另有 {data.fixed + data.holdout - data.cases.length}{" "}
          项用例未公开，已隐藏名称、材料和答案。
        </p>
      )}
    </div>
  );
}

function Collection({
  base,
  back,
  data,
  skills,
  lead,
  sid,
  read,
  edit,
  submit,
  busy,
}: {
  data: Row;
  skills: Row[];
  lead: boolean;
  sid?: string;
  base: string;
  back: () => void;
  read: (id: string, v?: number) => void;
  edit: () => void;
  submit: (body: Row) => void;
  busy: boolean;
}) {
  const [target, select] = useState(
    (data.skills.includes(sid) ? sid : "") || data.skills[0] || "",
  );
  const [outputs, write] = useState<string[]>();
  const [runId, show] = useState(data.selected || "");
  const run = data.runs?.find((r: Row) => r.id === runId);
  const system = data.kind === "system";
  const current = !system && data.versions[0].revision === data.revision;
  const linked = skills.filter((s) => data.skills.includes(s.id));
  const name = (id: string) =>
    skills.find((s) => s.id === id)?.name || "已不可用";
  const release = data.targets?.find((t: Row) => t.skill === target);
  return (
    <>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          if (
            !outputs?.some(Boolean) ||
            confirm("放弃已录入的输出并返回评测集？")
          )
            back();
        }}
      >
        <ArrowLeft size={16} />
        返回评测集
      </button>
      <div className="ds-bar">
        <h3>{data.name}</h3>
        {system ? (
          <small>{data.revision} · 只读</small>
        ) : (
          <select
            aria-label="评测集版本"
            value={data.revision}
            disabled={!!outputs || busy}
            onChange={(e) => read(data.id, +e.target.value)}
          >
            {data.versions.map((v: Row) => (
              <option value={v.revision} key={v.revision}>
                v{v.revision} · {v.actor} · {v.created}
              </option>
            ))}
          </select>
        )}
        {!system && lead && !outputs && (
          <>
            <button type="button" onClick={() => download(data)}>
              <Download size={16} />
              {data.holdout ? "导出含留出集的 JSON" : "导出 JSON"}
            </button>
            {current && (
              <button type="button" onClick={edit}>
                编辑用例
              </button>
            )}
          </>
        )}
      </div>
      <p>{data.description}</p>
      <p>
        固定 {data.fixed} 项 · 留出 {data.holdout} 项 · 关联{" "}
        {linked.map((s) => s.name).join("、") || "暂无"}
      </p>
      {system && linked.length > 0 && (
        <div className="sa-panel">
          <SkillTrials
            sid={linked[0].id}
            version={linked[0].version}
            autoPreview
          />
        </div>
      )}
      {!system && lead && (
        <>
          <div className="ds-note">
            自动评测与手工录入均按文本规则判分，保留空白和大小写。结果不影响发布审批。
          </div>
          {current && !linked.length && (
            <p>要开始评测，请先通过「编辑用例」关联已发布的 Skill。</p>
          )}
          {!current && (
            <p>当前为历史版本，可查看历史结果。切换到最新版本后可运行评测。</p>
          )}
          {linked.length > 0 && !run && (
            <div className="ds-bar">
              <select
                aria-label="待评测 Skill"
                disabled={!!outputs}
                value={target}
                onChange={(e) => select(e.target.value)}
              >
                {linked.map((s) => (
                  <option value={s.id} key={s.id}>
                    {s.name} · 当前 v{s.version}
                  </option>
                ))}
              </select>
              {!current ? null : !outputs ? (
                <button
                  type="button"
                  onClick={() => write(data.cases.map(() => ""))}
                >
                  录入实际输出
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    if (!outputs.some(Boolean) || confirm("放弃已录入的输出？"))
                      write(undefined);
                  }}
                >
                  取消录入
                </button>
              )}
            </div>
          )}
          {!outputs && !run && target && (
            <DatasetBatch
              key={target}
              path={base}
              data={data}
              skill={target}
              current={current}
            />
          )}
          {!outputs && data.runs.length > 0 && (
            <label>
              手工录入 · 最近 10 次{" "}
              <select value={runId} onChange={(e) => show(e.target.value)}>
                <option value="">只看用例</option>
                {data.runs.map((r: Row) => (
                  <option key={r.id} value={r.id}>
                    {name(r.skill)} v{r.version} · {r.actor} · {r.created} ·{" "}
                    {r.passed.filter(Boolean).length}/{r.passed.length}
                  </option>
                ))}
              </select>
            </label>
          )}
          {run && (
            <p>
              通过 {run.passed.filter(Boolean).length} / {run.passed.length} 项{" "}
              <button type="button" onClick={() => show("")}>
                返回用例
              </button>
            </p>
          )}
        </>
      )}
      <h4>用例明细 · {data.cases.length} 项可查看</h4>
      <Samples
        data={data}
        run={run}
        outputs={outputs}
        write={
          outputs
            ? (i, text) => write(outputs.map((s, j) => (i === j ? text : s)))
            : undefined
        }
      />
      {outputs && (
        <div className="ds-bar ds-actions">
          <small>
            已录入 {outputs.filter(Boolean).length} / {outputs.length} 项
          </small>
          <button
            type="button"
            disabled={busy || !release || outputs.some((t) => !t)}
            className="solid"
            onClick={() =>
              submit({ ...release, revision: data.revision, outputs })
            }
          >
            判分并保存结果
          </button>
        </div>
      )}
    </>
  );
}

export function SkillDatasets({ team, sid }: { team: string; sid?: string }) {
  return <DatasetPanel key={team + "/" + sid} team={team} sid={sid} />;
}
function DatasetPanel({ team, sid }: { team: string; sid?: string }) {
  const base = "/spaces/" + team + "/datasets";
  const [catalog, set] = useState<Row>();
  const [data, open] = useState<Row>();
  const [draft, edit] = useState<Row>();
  const [q, search] = useState("");
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const start = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (data || draft) start.current?.scrollIntoView({ block: "nearest" });
  }, [data, draft]);
  useEffect(() => {
    let live = true;
    api(base)
      .then((d) => {
        if (live) set(d);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [base]);
  async function request(fn: () => Promise<void>) {
    wait(true);
    fail("");
    try {
      await fn();
      start.current?.scrollIntoView({ block: "nearest" });
    } catch (e: any) {
      fail(e.message);
      if ([403, 404].includes(e.status)) {
        open(undefined);
        edit(undefined);
        set(undefined);
      }
    } finally {
      wait(false);
    }
  }
  function read(id: string, revision = 0) {
    void request(async () =>
      open(await api(base + "/" + id + "?revision=" + revision)),
    );
  }
  function create(fields: Row = {}) {
    fail("");
    edit({
      name: "",
      description: "",
      cases: [blank()],
      skills: sid ? [sid] : [],
      id: "",
      revision: 0,
      ...fields,
    });
  }
  async function importFile(file: File) {
    fail("");
    try {
      if (file.size > 5_000_000) throw new Error("文件不能超过 5 MB");
      const d = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      if (
        typeof d?.name !== "string" ||
        d.name.length > 80 ||
        typeof (d.description ?? "") !== "string" ||
        (d.description?.length ?? 0) > 500 ||
        !Array.isArray(d.cases) ||
        !d.cases.length ||
        d.cases.length > 100
      )
        throw new Error("请使用模板格式，包含 1 至 100 个用例");
      const cases = d.cases.map((r: Row, i: number) => {
        if (
          !r ||
          [r.name, r.input, r.expected].some((v) => typeof v !== "string") ||
          r.name.length > 100 ||
          r.input.length > 5000 ||
          r.expected.length > 5000 ||
          !["fixed", "holdout"].includes(r.split ?? "fixed") ||
          !["equals", "contains"].includes(r.rule ?? "equals")
        )
          throw new Error(
            "请检查第 " + (i + 1) + " 项的名称、输入、预期输出、分组和规则",
          );
        return {
          name: r.name,
          input: r.input,
          expected: r.expected,
          rule: r.rule ?? "equals",
          split: r.split ?? "fixed",
        };
      });
      create({ name: d.name, description: d.description || "", cases });
    } catch (e: any) {
      fail(
        e instanceof SyntaxError
          ? "无法解析 JSON，请参考下载的模板。"
          : e.message,
      );
    }
  }
  const items: Row[] = (catalog?.items || []).filter(
    (d: Row) =>
      (!sid || d.skills.includes(sid)) &&
      [
        d.name,
        d.description,
        ...catalog!.skills
          .filter((s: Row) => d.skills.includes(s.id))
          .map((s: Row) => s.name),
      ]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  return (
    <div className="ds" aria-label="评测集管理">
      <div ref={start} />
      {!catalog && !error && <p role="status">正在加载评测集…</p>}
      {catalog && (
        <>
          {draft ? (
            <Editor
              initial={draft}
              skills={catalog.skills}
              busy={busy}
              cancel={() => {
                if (confirm("放弃本次未保存的用例修改？")) {
                  edit(undefined);
                  fail("");
                }
              }}
              submit={(body) =>
                request(async () => {
                  const saved = await api(base, body);
                  edit(undefined);
                  search("");
                  set(await api(base));
                  open(await api(base + "/" + saved.id));
                })
              }
            />
          ) : data ? (
            <>
              <Collection
                key={
                  data.id +
                  "-" +
                  data.revision +
                  "-" +
                  (data.runs?.[0]?.id || "")
                }
                back={() => {
                  open(undefined);
                  fail("");
                }}
                {...{ data, sid, read, busy, base }}
                lead={catalog.lead}
                skills={catalog.skills}
                edit={() =>
                  create({
                    id: data.id,
                    revision: data.revision,
                    name: data.name,
                    description: data.description,
                    cases: data.cases,
                    skills: data.skills,
                  })
                }
                submit={(body) =>
                  request(async () => {
                    const saved = await api(
                      base + "/" + data.id + "/observations",
                      body,
                    );
                    open({
                      ...(await api(base + "/" + data.id)),
                      selected: saved.id,
                    });
                  })
                }
              />
            </>
          ) : (
            <>
              <div className="ds-bar">
                <h3>
                  <Database size={18} />
                  {sid ? "关联评测集" : "空间评测集"}
                </h3>
                {catalog.lead && (
                  <>
                    <button type="button" onClick={() => download(example)}>
                      <Download size={15} />
                      下载模板
                    </button>
                    <input
                      ref={input}
                      type="file"
                      accept=".json,application/json"
                      hidden
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) void importFile(file);
                        e.target.value = "";
                      }}
                    />
                    <button
                      type="button"
                      onClick={() => input.current?.click()}
                    >
                      <Upload size={15} />
                      导入 JSON
                    </button>
                    <button
                      type="button"
                      className="solid"
                      onClick={() => create()}
                    >
                      <Plus size={16} />
                      新建评测集
                    </button>
                  </>
                )}
              </div>
              <p>
                {catalog.lead
                  ? "选择评测集，运行已关联的 Skill，或对比两个发布版本的表现。"
                  : "打开评测集查看公开用例的输入和预期输出。"}
              </p>
              <label className="ds-search">
                <Search size={16} />
                <input
                  aria-label="搜索评测集"
                  placeholder="搜索评测集或关联 Skill"
                  value={q}
                  onChange={(e) => search(e.target.value)}
                />
              </label>
              <div className="ds-bar">
                <small>共 {items.length} 个评测集</small>
                {q && (
                  <button type="button" onClick={() => search("")}>
                    清空搜索
                  </button>
                )}
              </div>
              {catalog.warning && (
                <p role="alert">部分服务端评测配置无效，请联系管理员。</p>
              )}
              {items.map((d) => (
                <button
                  className="ds-row"
                  disabled={busy}
                  key={d.id}
                  type="button"
                  onClick={() => read(d.id)}
                >
                  <span>
                    <strong>{d.name}</strong>
                    <small>
                      {d.kind === "system"
                        ? d.revision
                        : "v" + d.revision + " · " + d.actor}
                      {d.description && " · " + d.description}
                    </small>
                  </span>
                  <span
                    className={d.kind === "system" ? "ds-mode auto" : "ds-mode"}
                  >
                    {d.kind === "system" ? "验证器评测" : "文本评测"}
                  </span>
                  <span>
                    固定 {d.fixed} · 留出 {d.holdout}
                    <small>关联 {d.skills.length} 个 Skill</small>
                  </span>
                  <ChevronRight size={17} />
                </button>
              ))}
              {!items.length && (
                <p className="ds-note">
                  {q
                    ? "没有匹配的评测集。"
                    : catalog.lead
                      ? "暂无评测集。新建用例或导入 JSON，保存时可同时关联多个 Skill。"
                      : "暂无评测集，可联系空间负责人创建。"}
                </p>
              )}
            </>
          )}
        </>
      )}
      {busy && <p role="status">正在加载…</p>}
      {error && (
        <p role="alert">
          {error}
          {!catalog && (
            <button
              type="button"
              onClick={() => request(async () => set(await api(base)))}
            >
              重新加载
            </button>
          )}
        </p>
      )}
    </div>
  );
}
