import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";
import { types } from "./Capabilities";
import { CapabilityDetail } from "./TeamSkills";
import "./assistants.css";

function useSettings(path: string) {
  const [data, load] = useState<Row>(),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    api(path)
      .then((r) => {
        if (live) load(r);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [path]);
  return { data, error, fail };
}
function seed(b: Row, extra = "") {
  const common = {
    name: b.name + " · 团队版",
    description: b.description,
    tags: [],
    phases: [],
  };
  const content =
    b.kind === "skill"
      ? "---\nname: " +
        b.name +
        "\ndescription: " +
        b.description +
        "\n---\n\n" +
        b.instructions
      : JSON.stringify(
          b.kind === "agent"
            ? {
                ...common,
                runtime: "wiki",
                role: "Wiki 知识维护专家",
                instructions: [b.instructions, extra]
                  .filter(Boolean)
                  .join("\n"),
                references: [],
              }
            : { ...common, template: b.instructions },
          null,
          2,
        );
  return {
    kind: b.kind,
    content,
    template_release: b.release_id,
    summary: "基于 " + b.name + " v" + b.version + " 派生",
  };
}

export function Builtins({
  initialId,
  spaces,
  q,
  refresh,
}: {
  initialId?: string;
  spaces: Row[];
  q: string;
  refresh: () => void;
}) {
  const { data, error } = useSettings("/assistants/builtins");
  const [draft, open] = useState<Row>(),
    [team, setTeam] = useState(spaces[0]?.id || "");
  const space = spaces.find((s) => s.id === team);
  if (!data) return <p>{error || "正在读取内置资源…"}</p>;
  const items = data.filter(
    (b: Row) =>
      (!initialId || b.id === initialId) &&
      [b.name, types[b.kind], b.description]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  return (
    <div className="as-tools">
      {draft && (
        <CapabilityDetail
          space={space}
          detail={draft}
          close={() => open(undefined)}
          refresh={() => {
            location.hash = "space/" + team + "/skills";
            refresh();
          }}
        />
      )}
      <div className="line">
        <span>
          平台维护原版，团队副本独立审核与发布。
          {initialId && <a href="#market/builtin">查看所有内置资源</a>}
        </span>
        {!!spaces.length && (
          <label>
            目标空间
            <select value={team} onChange={(e) => setTeam(e.target.value)}>
              {spaces.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="rm-grid">
        {items.map((b: Row) => (
          <section className="rm-card" key={b.id}>
            <small>
              内置 · {types[b.kind]} · v{b.version}
            </small>
            <h3>{b.name}</h3>
            <p>{b.description}</p>
            <details>
              <summary>查看{b.runtime === "tool" ? "工具" : "内容"}</summary>
              <pre>{b.instructions}</pre>
            </details>
            <div className="line rm-foot">
              {space && b.runtime !== "tool" && (
                <button onClick={() => open(seed(b))}>派生团队版本</button>
              )}
              {b.runtime === "wiki" && space?.role === "lead" && (
                <a href={"#space/" + team + "/skills"}>配置到空间 →</a>
              )}
              {b.runtime === "tool" && <small>随客户端提供，无需安装</small>}
            </div>
          </section>
        ))}
      </div>
      {!items.length && <p>没有匹配的内置资源</p>}
    </div>
  );
}

export function Reference({ spaces, item }: { spaces: Row[]; item: Row }) {
  const options = spaces.filter(
    (t) => t.kind === "shared" && t.role === "lead" && t.id !== item.team,
  );
  const [target, choose] = useState(options[0]?.id || ""),
    [notice, set] = useState(""),
    [busy, wait] = useState(false);
  if (!target) return null;
  return (
    <section className="sg-scope">
      <b>引用到共享空间</b>
      <small>
        引用固定到市场 v{item.version}
        ，再次引用可更新版本。成员自行决定是否启用。
      </small>
      <div className="line">
        <select
          aria-label="引用目标空间"
          value={target}
          onChange={(e) => {
            choose(e.target.value);
            set("");
          }}
        >
          {options.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </select>
        <button
          disabled={busy}
          onClick={async () => {
            wait(true);
            try {
              await api("/assistants/space/" + target, {
                action: "reference",
                resource: item.id,
                version: item.version,
              });
              set("已引用");
            } catch (e: any) {
              set(e.message);
            } finally {
              wait(false);
            }
          }}
        >
          引用到空间
        </button>
      </div>
      {notice && (
        <p role="status">
          {notice}{" "}
          {notice === "已引用" && (
            <a href={"#space/" + target + "/skills"}>前往空间 →</a>
          )}
        </p>
      )}
    </section>
  );
}

export function EnvironmentAssistant({
  project,
  desktop,
}: {
  project: string;
  desktop?: boolean;
}) {
  const [selected, select] = useState(""),
    [info, load] = useState<Row>(),
    [message, report] = useState("");
  useEffect(() => {
    let live = true;
    api("/assistants/runtime", { project })
      .then((r) => {
        if (live) {
          load(r);
          select(r.active?.id || "");
        }
      })
      .catch((e) => {
        if (live) report(e.message);
      });
    return () => {
      live = false;
    };
  }, [project]);
  const agent = info?.agents.find((a: Row) => a.id === selected);
  return (
    <section className="panel as-tools">
      <h3>默认工作助手</h3>
      {info && (
        <>
          {info.unavailable && (
            <small>原默认助手或其依赖已不可用，当前使用通用助手。</small>
          )}
          <div className="line">
            <select
              aria-label="默认工作助手"
              value={selected}
              onChange={(e) => {
                select(e.target.value);
                report("");
              }}
            >
              <option value="">通用助手</option>
              {info.agents.map((a: Row) => (
                <option key={a.id} value={a.id} disabled={!a.valid}>
                  {a.name} v{a.version} · {a.owner}
                  {!a.valid ? "（依赖不可用）" : ""}
                </option>
              ))}
            </select>
            <button
              className="outline"
              onClick={async () => {
                try {
                  await api("/assistants/default", {
                    project,
                    agent: selected,
                    version: agent?.version || 0,
                  });
                  load({ ...info, unavailable: false });
                  report("已保存，DSH 下轮生效");
                } catch (e: any) {
                  report(e.message);
                }
              }}
            >
              保存默认助手
            </button>
          </div>
          {desktop && (
            <>
              {info.agents
                .filter((a: Row) => a.id === selected || !a.valid)
                .map((a: Row) => (
                  <div className="ec-deps" key={a.id}>
                    <b>
                      {a.name} v{a.version} ·{" "}
                      {a.valid ? "依赖清单" : "依赖不可用"}
                    </b>
                    {!a.dependencies.length && <p>无需其他资源。</p>}
                    {a.dependencies.map((d: Row, i: number) => (
                      <div key={i}>
                        <span>
                          {d.name || "依赖项 " + (i + 1)}{" "}
                          {d.version ? "v" + d.version : ""}
                        </span>
                        <small data-status={d.status}>
                          {(
                            {
                              ready: "可用",
                              manual: "需手动连接",
                              oversize: "超过加载上限",
                              scope: "未纳入环境检索",
                              conflict: "与环境版本或关闭设置冲突",
                              unavailable: "不可用",
                            } as Row
                          )[d.status] || d.status}
                        </small>
                      </div>
                    ))}
                  </div>
                ))}
              {!info.agents.length && (
                <p>当前环境没有已启用的工作助手，可在“环境能力”中配置。</p>
              )}
            </>
          )}
          {agent && (
            <p>
              {agent.role} · <a href={"#skills/" + agent.id}>查看助手与依赖</a>
            </p>
          )}
          <small>
            选择后，DSH 会向当前模型提供角色指令，并允许按需读取关联的 Skill 与
            Prompt。会话选择优先。
          </small>
          {info.recommended.map((a: Row) => (
            <p key={a.phase}>
              {a.phase || "空间"}推荐　
              <a href={(a.external ? "#market/resource/" : "#skills/") + a.id}>
                {a.name} v{a.version} →
              </a>
            </p>
          ))}
        </>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}

export function SpaceAssistants({
  space,
  refresh,
}: {
  space: Row;
  refresh: () => void;
}) {
  const path = "/assistants/space/" + space.id;
  const { data: d, error, fail } = useSettings(path);
  const projects: Row[] = (space.projects || []).filter(
    (p: Row) => p.enabled && p.status !== "已归档",
  );
  const [projectId, setProject] = useState(
    projects.length === 1 ? projects[0].id : "",
  );
  const [phase, setPhase] = useState(""),
    [draft, open] = useState<Row>(),
    [busy, wait] = useState(false),
    [inspect, show] = useState<Row>();
  if (!d) return <small>{error}</small>;
  const lead = space.role === "lead",
    w = d.wiki,
    refs = d.options.filter((a: Row) => a.external);
  const local = d.options.filter((a: Row) => a.runtime === "harness");
  const wiki = d.options.filter((a: Row) => a.runtime === "wiki");
  const selected = d.advice.find(
    (r: Row) => r.phase === phase && (!phase || r.project_id === projectId),
  );
  async function save(body: Row) {
    wait(true);
    try {
      await api(path, body);
      refresh();
    } catch (e: any) {
      fail(e.message);
      wait(false);
    }
  }
  async function view(a: Row) {
    try {
      const detail = await api(
        "/skills?market=" + !!a.external + "&sid=" + a.id,
      );
      if (detail.version !== a.version) throw Error("版本已变化，请刷新");
      show(detail);
    } catch (e: any) {
      fail(e.message);
    }
  }
  if (!lead && !refs.length && !d.advice.length) return null;
  return (
    <div className="as-tools">
      {draft && (
        <CapabilityDetail
          detail={draft}
          space={space}
          refresh={refresh}
          close={() => open(undefined)}
        />
      )}
      {inspect && (
        <CapabilityDetail
          detail={inspect}
          refresh={refresh}
          close={() => show(undefined)}
        />
      )}
      {error && <p role="alert">{error}</p>}
      <div className="as-row">
        <details>
          <summary>
            空间引用 · {refs.length}
            {lead && d.stale.length ? "　有失效引用" : ""}
          </summary>
          {refs.map((a: Row) => (
            <div className="line" key={a.id}>
              <button onClick={() => view(a)}>
                {types[a.kind]} · {a.name} v{a.version} · {a.owner} →
              </button>
              {lead && (
                <button
                  disabled={busy}
                  onClick={() => {
                    if (confirm("取消空间引用及相关推荐？个人启用不受影响。"))
                      save({
                        action: "remove",
                        resource: a.id,
                        version: a.version,
                      });
                  }}
                >
                  取消引用
                </button>
              )}
            </div>
          ))}
          {lead &&
            d.stale.map((r: Row) => (
              <div className="line" key={r.resource}>
                <small>
                  {r.resource} v{r.version} 已下架或被替换
                </small>
                <button onClick={() => save({ ...r, action: "remove" })}>
                  移除失效引用
                </button>
              </div>
            ))}
          <a href="#market/skills">从资源市场引用 →</a>
        </details>
        <details>
          <summary>工作助手推荐 · {d.advice.length}</summary>
          {d.advice.map((r: Row) => {
            const a = local.find(
              (x: Row) => x.id === r.resource && x.version === r.version,
            );
            return (
              <div className="line" key={r.project_id + r.phase}>
                <span>
                  {r.phase ? r.project_name + " · " + r.phase : "空间默认"}
                </span>
                {a ? (
                  <button onClick={() => view(a)}>
                    {a.name} v{r.version} →
                  </button>
                ) : (
                  <small>版本不可用，请重新指定</small>
                )}
              </div>
            );
          })}
          {lead && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const a = local.find(
                  (x: Row) =>
                    x.id === new FormData(e.currentTarget).get("agent"),
                );
                save({
                  action: "recommend",
                  phase,
                  project_id: phase && projects.length ? projectId : "",
                  resource: a?.id || "",
                  version: a?.version || 0,
                });
              }}
            >
              {phase && projects.length > 0 && (
                <select
                  aria-label="推荐项目"
                  required
                  value={projectId}
                  onChange={(e) => setProject(e.target.value)}
                >
                  <option value="">请选择项目</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              )}
              <select
                aria-label="推荐阶段"
                value={phase}
                onChange={(e) => setPhase(e.target.value)}
              >
                <option value="">空间默认</option>
                {["概念", "计划", "开发", "验证", "发布", "生命周期"].map(
                  (k) => (
                    <option key={k}>{k}</option>
                  ),
                )}
              </select>
              <select
                name="agent"
                aria-label="推荐助手"
                key={projectId + phase}
                defaultValue={selected?.resource || ""}
              >
                <option value="">不指定助手</option>
                {local.map((a: Row) => (
                  <option key={a.id} value={a.id}>
                    {a.name} v{a.version} · {a.owner}
                  </option>
                ))}
              </select>
              <button disabled={busy} className="outline">
                保存推荐
              </button>
              <small>仅推荐给关联此空间的工作环境，成员自行启用。</small>
            </form>
          )}
        </details>
        {lead && (
          <details>
            <summary>Wiki 维护助手 · {w.name}</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const d = new FormData(e.currentTarget);
                const a = wiki.find((x: Row) => x.id === d.get("wiki"));
                if (
                  confirm(
                    "应用到本空间所有知识库？现有自动整理草稿将失效，已开启自动整理的库会重新生成。",
                  )
                )
                  save({
                    action: "wiki",
                    revision: w.revision,
                    resource: a?.id || "wiki",
                    version: a?.version || 1,
                    extra: d.get("extra"),
                  });
              }}
            >
              <label>
                服务端助手
                <select
                  name="wiki"
                  defaultValue={w.unavailable ? "wiki" : w.resource}
                >
                  <option value="wiki">平台内置 · Wiki 知识维护助手 v1</option>
                  {wiki.map((a: Row) => (
                    <option key={a.id} value={a.id}>
                      {a.name} v{a.version}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                团队补充要求
                <textarea
                  name="extra"
                  rows={3}
                  defaultValue={w.extra}
                  maxLength={2000}
                  placeholder="例如，按硬件平台、协议和故障类型组织知识，保留原始参数。"
                />
              </label>
              <small>
                与各库原有提示词一起使用，沿用各库的触发条件和发布审核设置。
              </small>
              <div className="line">
                <button
                  type="button"
                  onClick={(e) => {
                    const extra = String(
                      new FormData(e.currentTarget.form!).get("extra"),
                    );
                    open(
                      seed(
                        {
                          kind: "agent",
                          name: "Wiki 维护助手",
                          release_id:
                            w.resource === "wiki" || w.unavailable
                              ? "builtin_wiki@1"
                              : undefined,
                          version: w.version,
                          description: "空间知识整理与来源核对",
                          instructions: w.instructions,
                        },
                        extra,
                      ),
                    );
                  }}
                >
                  派生为团队助手
                </button>
                <button disabled={busy} className="outline">
                  保存维护配置
                </button>
              </div>
            </form>
          </details>
        )}
      </div>
      {lead && d.events.length > 0 && (
        <details>
          <summary>空间配置记录</summary>
          {d.events.map((e: Row, i: number) => (
            <p key={i}>
              {e.action} · {e.actor} · {e.created}
            </p>
          ))}
        </details>
      )}
    </div>
  );
}
