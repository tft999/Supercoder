import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";

export const types: Row = {
  skill: "Skill",
  prompt: "Prompt",
  mcp: "MCP",
  agent: "Agent 配置",
  knowledge: "知识库",
};
const phases = ["概念", "计划", "开发", "验证", "发布", "生命周期"];
const split = (value: string) => [
  ...new Set(value.split(/[,，\s]+/).filter(Boolean)),
];

export function blank(kind: string) {
  return JSON.stringify(
    {
      name: "",
      description: "",
      tags: [],
      phases: [],
      ...(kind === "prompt"
        ? { template: "" }
        : kind === "mcp"
          ? { transport: "stdio", tools: [], permissions: "", env: [] }
          : { role: "", instructions: "", references: [] }),
    },
    null,
    2,
  );
}

function Preview({ template }: { template: string }) {
  const [values, update] = useState<Record<string, string>>({});
  const names = [
    ...new Set(
      Array.from(template.matchAll(/\{\{([A-Za-z_]\w*)\}\}/g), (m) => m[1]),
    ),
  ];
  const output = template.replace(
    /\{\{([A-Za-z_]\w*)\}\}/g,
    (original, key) =>
      (Object.prototype.hasOwnProperty.call(values, key) && values[key]) ||
      original,
  );
  const [message, report] = useState("");
  return (
    <section className="sg-scope">
      <b>试填 Prompt</b> <small>变量值仅在当前窗口使用</small>
      {names.map((name) => (
        <label key={name}>
          {name}
          <input
            value={
              Object.prototype.hasOwnProperty.call(values, name)
                ? values[name]
                : ""
            }
            onChange={(e) => {
              update({ ...values, [name]: e.target.value });
              report("");
            }}
          />
        </label>
      ))}
      <pre>{output}</pre>
      <button
        type="button"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(output);
            report("已复制");
          } catch {
            report("请选中上方文本复制");
          }
        }}
      >
        复制结果
      </button>{" "}
      {message}
    </section>
  );
}

function References({
  ids,
  change,
}: {
  ids: string[];
  change: (v: string[]) => void;
}) {
  const [options, load] = useState<Row[]>([]),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    api("/skills/references")
      .then((data) => {
        if (live) load(data);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, []);
  return (
    <div>
      <b>关联资源（可选）</b>
      <small>仅引用已发布的能力和有权访问的共享知识库，不授予权限。</small>
      {error && <p role="alert">{error}</p>}
      <select
        aria-label="添加关联资源"
        value=""
        onChange={(e) => change([...ids, e.target.value])}
      >
        <option value="" disabled>
          选择资源
        </option>
        {options
          .filter((i) => !ids.includes(i.id))
          .map((i) => (
            <option key={i.id} value={i.id}>
              {types[i.kind]} · {i.owner} / {i.name}
            </option>
          ))}
      </select>
      {ids.map((id) => {
        const i = options.find((o) => o.id === id);
        return (
          <div key={id} className="line">
            <span>
              {i
                ? types[i.kind] + " · " + i.owner + " / " + i.name
                : "不可用或正在读取"}
            </span>
            <button onClick={() => change(ids.filter((x) => x !== id))}>
              移除
            </button>
          </div>
        );
      })}
    </div>
  );
}

export function ConfigEditor({
  kind,
  content,
  set,
  locked,
}: {
  kind: string;
  content: string;
  set: (s: string) => void;
  locked: boolean;
}) {
  const data = JSON.parse(content);
  function change(k: string, v: any) {
    set(JSON.stringify({ ...data, [k]: v }, null, 2));
  }
  function input(
    k: string,
    title: string,
    placeholder: string,
    limit: number,
    area = false,
  ) {
    const props = {
      placeholder,
      maxLength: limit,
      value: data[k],
      onChange: (e: any) => change(k, e.target.value),
    };
    return (
      <label>
        {title}
        {area ? (
          <textarea {...props} />
        ) : (
          <input {...props} readOnly={locked && k === "name"} />
        )}
      </label>
    );
  }
  function list(k: string, title: string, placeholder: string) {
    return (
      <label>
        {title}
        <input
          defaultValue={data[k].join(", ")}
          placeholder={placeholder}
          onChange={(e) => change(k, split(e.target.value))}
        />
      </label>
    );
  }
  return (
    <div className="cap-form">
      {input("name", "名称", "空间内唯一，创建后不可修改", 64)}
      {input("description", "适用场景", "说明适用任务和预期产出", 1024)}
      {list("tags", "标签（可选）", "如 CAN, DBC, 嵌入式")}
      <b>适用阶段（可多选）</b>
      <div className="sg-tabs">
        {phases.map((p) => (
          <button
            key={p}
            aria-pressed={data.phases.includes(p)}
            onClick={() =>
              change(
                "phases",
                data.phases.includes(p)
                  ? data.phases.filter((x: string) => x !== p)
                  : [...data.phases, p],
              )
            }
          >
            {p}
          </button>
        ))}
      </div>
      {kind === "prompt" ? (
        <>
          {input(
            "template",
            "提示词模板",
            "请检查 {{module}} 的边界条件，列出测试用例。",
            12000,
            true,
          )}
          {data.template && <Preview template={data.template} />}
        </>
      ) : kind === "mcp" ? (
        <>
          <label>
            连接方式
            <select
              value={data.transport}
              onChange={(e) => change("transport", e.target.value)}
            >
              <option>stdio</option>
              <option>streamable-http</option>
              <option>sse</option>
            </select>
          </label>
          {list("tools", "工具清单", "如 read_dbc, list_signals")}
          {input(
            "permissions",
            "权限与使用限制",
            "如仅允许读取已授权仓库",
            500,
          )}
          {list("env", "环境变量名（可选）", "如 DBC_ROOT, SERVICE_TOKEN")}
          <small>
            只登记接入声明，不会连接服务或执行命令。请勿填写变量值或密钥。
          </small>
        </>
      ) : (
        <>
          <label>
            运行方式
            <select
              disabled={locked}
              value={data.runtime || "harness"}
              onChange={(e) => {
                if (
                  e.target.value === "wiki" &&
                  data.references.length &&
                  !confirm("Wiki 助手只读取目标库，切换将清空已有引用。")
                )
                  return;
                set(
                  JSON.stringify(
                    { ...data, runtime: e.target.value, references: [] },
                    null,
                    2,
                  ),
                );
              }}
            >
              <option value="harness">本地工作助手</option>
              <option value="wiki">空间 Wiki 维护助手</option>
            </select>
          </label>
          {input("role", "角色", "如车载通信测试工程师", 128)}
          {input(
            "instructions",
            "工作指令",
            "描述工作目标、输出格式与限制",
            8000,
            true,
          )}
          {data.runtime === "wiki" ? (
            <small>
              仅向已有 Wiki 维护流程提供指令，须由负责人绑定到空间。
            </small>
          ) : (
            <References
              ids={data.references}
              change={(v) => change("references", v)}
            />
          )}
        </>
      )}
    </div>
  );
}

export function ConfigPreview({ detail: d }: { detail: Row }) {
  const data = JSON.parse(d.content);
  if (d.kind === "prompt") return <Preview template={data.template} />;
  if (d.kind === "mcp")
    return (
      <section className="sg-scope">
        <b>{data.transport} · 仅登记</b>
        <p>工具　{data.tools.join("、")}</p>
        <p>权限　{data.permissions}</p>
        <p>环境变量　{data.env.join("、") || "无"}</p>
      </section>
    );
  return (
    <section className="sg-scope">
      <b>
        {data.runtime === "wiki" ? "Wiki 维护 · " : "本地助手 · "}
        {data.role}
      </b>
      <pre>{data.instructions}</pre>
      {d.dependencies?.map((r: Row) => (
        <p key={r.id}>
          {r.unavailable
            ? "关联资源不可用或未授权"
            : types[r.kind] +
              " · " +
              r.name +
              (r.version ? " v" + r.version : "")}
        </p>
      ))}
    </section>
  );
}
