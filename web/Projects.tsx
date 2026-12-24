import { useDesktopSpace } from "./SpaceDesktop";
import "./environmentDesktop.css";
import { EnvironmentResources } from "./EnvironmentResources";
import { EnvironmentAssistant } from "./Assistants";
import { useState, type ReactNode } from "react";
import {
  FolderGit2,
  Plus,
  GitBranch,
  ArrowLeft,
  ChevronRight,
  FolderOpen,
} from "lucide-react";
import type { Row } from "./deskApi";
import "./projects.css";
type Save = (path: string, data: Row, next?: (r: Row) => string) => void;

function Choices({ books, selected }: { books: Row[]; selected: string[] }) {
  return (
    <div>
      {books.map((b) => (
        <label className="choice" key={b.id}>
          <input
            type="checkbox"
            name="libraries"
            value={b.id}
            disabled={!b.options.agent}
            defaultChecked={b.options.agent && selected.includes(b.id)}
          />
          {b.owner} / {b.name}
          <small>{b.options.agent ? b.docs + " 份资料" : "已禁用 Agent"}</small>
        </label>
      ))}
    </div>
  );
}

function LibraryPicker({
  books,
  selected,
}: {
  books: Row[];
  selected: string[];
}) {
  const [q, query] = useState(""),
    [picked, set] = useState(new Set(selected)),
    [only, filter] = useState(false);
  const choices = books.filter((b) => b.options.agent && picked.has(b.id));
  const shown = books.filter(
    (b) =>
      (!only || choices.includes(b)) &&
      [b.owner, b.name]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  return (
    <div className="ec-picker">
      <div className="ec-filter">
        <input
          type="search"
          aria-label="筛选知识库"
          placeholder="搜索知识库或来源空间"
          value={q}
          onChange={(e) => query(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.preventDefault();
          }}
        />
        <button type="button" aria-pressed={only} onClick={() => filter(!only)}>
          {only ? "显示全部" : "只看已选"} · {choices.length}
        </button>
      </div>
      {choices.map((b) => (
        <input type="hidden" key={b.id} name="libraries" value={b.id} />
      ))}
      <div>
        {shown.map((b) => (
          <label key={b.id} className="choice">
            <input
              type="checkbox"
              disabled={!b.options.agent}
              checked={b.options.agent && picked.has(b.id)}
              onChange={(e) => {
                const next = new Set(picked);
                if (e.target.checked) next.add(b.id);
                else next.delete(b.id);
                set(next);
              }}
            />
            {b.owner} / {b.name}
            <small>
              {b.options.agent ? b.docs + " 份资料" : "已禁用 Agent"}
            </small>
          </label>
        ))}
        {!shown.length && <p>没有匹配的知识库。</p>}
      </div>
    </div>
  );
}

export function Recommendations({
  space,
  books,
  groups,
  save,
}: {
  space: Row;
  books: Row[];
  groups: Row[];
  save: Save;
}) {
  const [repo, R] = useState("");
  const existing = groups.filter((g) => g.team === space.id);
  const current = existing.find((g) => g.repository === repo);
  return (
    <details className="panel recommend">
      <summary>
        仓库知识库推荐 · {existing.filter((g) => g.libraries.length).length} 条
      </summary>
      <p>
        成员可按仓库采用配置。推荐不会授予权限，也不会修改成员已有的工作环境。
      </p>
      <div className="inline wrap">
        {existing.map((g) => (
          <button key={g.repository} onClick={() => R(g.repository)}>
            {g.repository}
          </button>
        ))}
        <button onClick={() => R("")}>新增推荐</button>
      </div>
      <form
        className="panel"
        key={repo}
        onSubmit={(e) => {
          e.preventDefault();
          const d = new FormData(e.currentTarget);
          const libs = d.getAll("libraries");
          if (!libs.length && !current?.libraries.length) return;
          if (!libs.length && !confirm("撤销此仓库的推荐？")) return;
          save("/spaces/" + space.id + "/recommend", {
            repository: d.get("repo"),
            libraries: libs,
          });
        }}
      >
        <label>
          仓库地址
          <input
            name="repo"
            required
            defaultValue={repo}
            readOnly={!!current}
            placeholder="git.example.com/team/payment-service"
          />
        </label>
        <Choices books={books} selected={current?.libraries || []} />
        <small>
          {current
            ? "取消所有勾选并保存可撤销推荐。"
            : "请选择至少一个知识库。"}
        </small>
        <button className="solid">保存推荐</button>
      </form>
    </details>
  );
}

export function Projects({
  state,
  id,
  save,
  template,
  search,
}: {
  state: Row;
  id: string;
  save: Save;
  template: string;
  search: (books: Row[]) => ReactNode;
}) {
  const desktop = useDesktopSpace();
  const Picker = desktop ? LibraryPicker : Choices;
  const [q, query] = useState("");
  const projects: Row[] = state.contexts,
    books: Row[] = state.books,
    groups: Row[] = state.recommendations || [];
  const current = projects.find((c) => c.id === id);
  const options: Row[] = state.spaces.flatMap((s: Row) =>
    (s.projects || [])
      .filter((p: Row) => p.enabled && p.status !== "已归档")
      .map((p: Row) => ({ ...p, spaceName: s.name })),
  );
  const keyOf = (g: Row) =>
    encodeURIComponent((g.ipd?.project_id || g.team) + "@" + g.repository);
  const sources = groups.filter(
    (g) =>
      keyOf(g) === template ||
      encodeURIComponent(g.team + "@" + g.repository) === template,
  );
  const source = sources.length === 1 ? sources[0] : undefined;
  const [copy, C] = useState("");
  const [editing, edit] = useState(id === "new");
  const inherited = projects.find((c) => c.id === copy);
  const origin = inherited || current || source;
  const selected = books.filter(
    (b) => current?.libraries.includes(b.id) && b.options.agent,
  );
  const pending = groups.filter(
    (g) =>
      !projects.some(
        (c) =>
          c.repository === g.repository &&
          (!g.ipd || c.ipd?.project_id === g.ipd.project_id) &&
          g.libraries.every((k: string) => c.libraries.includes(k)),
      ),
  );
  if (!id)
    return (
      <>
        <div className="line">
          <h1>我的工作环境</h1>
          <button
            className="solid"
            onClick={() => (location.hash = "environments/new")}
          >
            <Plus />
            关联工作环境
          </button>
        </div>
        <p>
          每个工作环境独立选择知识库和工具。IDE
          根据工作目录加载环境，网页默认环境只用于工作台和未提供目录的客户端。
        </p>
        <a className="dn-tools" href="#tools">
          工具与连接 →
        </a>
        {desktop && (
          <div className="ec-filter">
            <input
              type="search"
              aria-label="搜索工作环境"
              placeholder="搜索环境、仓库、项目或知识库"
              value={q}
              onChange={(e) => query(e.target.value)}
            />
          </div>
        )}
        <div className="projectgrid">
          {projects.map((p) => {
            const list = books.filter(
              (b) => p.libraries.includes(b.id) && b.options.agent,
            );
            if (
              desktop &&
              ![
                p.name,
                p.repository,
                p.ipd?.name,
                p.description,
                ...list.map((b) => b.name),
              ]
                .join(" ")
                .toLowerCase()
                .includes(q.trim().toLowerCase())
            )
              return null;
            return (
              <a
                href={"#environments/" + p.id}
                key={p.id}
                className="projecttile"
              >
                <div className="line">
                  <span className="projecticon">
                    {p.repository ? <FolderGit2 /> : <FolderOpen />}
                  </span>
                  {!!p.active && <span className="state done">网页默认</span>}
                  <ChevronRight />
                </div>
                <strong>{p.name}</strong>
                {p.ipd && (
                  <small>
                    {p.ipd.name} · {p.ipd.phase} · {p.ipd.status}
                  </small>
                )}
                <small>{p.repository || "本地目录 / 手动选择"}</small>
                <p>
                  {p.description ||
                    list.map((b) => b.name).join(" · ") ||
                    "尚未选择知识库"}
                </p>
                <div className="inline wrap">
                  <span>{list.length} 个库</span>
                  <span>{new Set(list.map((b) => b.team)).size} 个空间</span>
                  <span>
                    {Number(!!p.tools?.search) + Number(!!p.tools?.artifacts)}{" "}
                    项工具
                  </span>
                </div>
                <small>
                  {p.last_seen
                    ? "最近核对环境 · " + p.last_seen
                    : "尚无客户端核对记录"}
                </small>
              </a>
            );
          })}
        </div>
        {desktop && <p className="ec-no-match">没有匹配的工作环境。</p>}
        {!!pending.length && (
          <>
            <h2>来自共享空间的推荐</h2>
            {pending.map((g) => {
              const same = projects.find(
                (p) =>
                  p.repository === g.repository &&
                  (!g.ipd || !p.ipd || p.ipd.project_id === g.ipd.project_id),
              );
              return (
                <a
                  className="item panel"
                  key={keyOf(g)}
                  href={"#environments/" + (same?.id || "new") + "/" + keyOf(g)}
                >
                  <GitBranch />
                  <span>
                    {g.repository}
                    <small>
                      {g.name} · {g.ipd?.phase}{" "}
                      {books
                        .filter((b) => g.libraries.includes(b.id))
                        .map((b) => b.name)
                        .join("、")}
                    </small>
                  </span>
                  查看推荐 <ChevronRight />
                </a>
              );
            })}
          </>
        )}
        <div className="projecthelp">
          <b>如何关联正在开发的项目？</b>
          <p>
            在已经连接 Supercoder MCP 的 IDE 中打开目录，告诉 Agent
            “把当前目录关联到我的支付项目”。首次确认后，这台设备会记住关联。新设备或新目录需要再次确认。
          </p>
        </div>
      </>
    );
  if (!current && id !== "new")
    return <a href="#environments">工作环境不存在，返回我的工作环境</a>;
  const recommended =
    source && (!current || current.repository === source.repository)
      ? source
      : null;
  const isEdit = editing || !!recommended;
  const tabs = [
    ["knowledge", "知识与工具"],
    ...(state.environment_choices ? [["resources", "环境能力"]] : []),
    ...(state.assistants_enabled ? [["assistant", "默认助手"]] : []),
    ["connection", "目录关联"],
  ];
  const active = tabs.find(([k]) => k === template)?.[0] || "knowledge";
  const show = (name: string) => !desktop || name === active;
  const root = "#environments/" + id + "/";
  return (
    <>
      <a className="back" href="#environments">
        <ArrowLeft />
        我的工作环境
      </a>
      <div className="line">
        <h1>{current?.name || "关联工作环境"}</h1>
        {current && !isEdit && (
          <button className="solid" onClick={() => edit(true)}>
            编辑工作环境
          </button>
        )}
      </div>
      {!isEdit && current?.ipd && (
        <a
          href={"#space/" + current.ipd.team + "/ipd/" + current.ipd.project_id}
        >
          {state.spaces.find((s: Row) => s.id === current.ipd.team)?.name} /{" "}
          {current.ipd.name} · {current.ipd.phase}阶段 · {current.ipd.status} →
        </a>
      )}
      {isEdit ? (
        <form
          className="panel"
          onSubmit={(e) => {
            e.preventDefault();
            const d = new FormData(e.currentTarget);
            save(
              "/contexts",
              {
                id: current?.id || "",
                name: d.get("name"),
                repository: d.get("repository"),
                space:
                  options.find((p) => p.id === d.get("project_id"))?.team || "",
                project_id: d.get("project_id") || "",
                description: d.get("description"),
                activate: d.has("activate"),
                search: d.has("search"),
                artifacts: d.has("artifacts"),
                libraries: d.getAll("libraries"),
              },
              (r) => "environments/" + r.id,
            );
          }}
        >
          {recommended && (
            <b>采用「{recommended.name}」推荐配置，可自由增减知识库</b>
          )}
          <label>
            环境名称
            <input
              name="name"
              required
              maxLength={80}
              defaultValue={
                current?.name || recommended?.repository.split("/").pop()
              }
              placeholder="例如：支付系统开发"
            />
          </label>
          <label>
            Git 仓库地址（可选）
            <input
              name="repository"
              defaultValue={current?.repository || recommended?.repository}
              placeholder="git.example.com/team/payment-service"
            />
          </label>
          <small>
            支持 HTTPS 与
            SSH。请勿填写密钥或本地路径。普通文件夹留空即可。保存后还需在 IDE
            确认目录关联。
          </small>
          <label>
            关联团队项目（可选）
            <select
              name="project_id"
              defaultValue={
                recommended?.ipd?.project_id || current?.ipd?.project_id || ""
              }
            >
              <option value="">仅个人使用</option>
              {options.map((s: Row) => (
                <option key={s.id} value={s.id}>
                  {s.spaceName} / {s.name} · {s.phase}
                </option>
              ))}
            </select>
          </label>
          <label>
            环境说明
            <input
              name="description"
              maxLength={240}
              defaultValue={current?.description}
              placeholder="环境用途与知识使用范围"
            />
          </label>
          {!current && !recommended && (
            <label>
              复用其他环境配置
              <select value={copy} onChange={(e) => C(e.target.value)}>
                <option value="">从空白开始</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {desktop && copy && (
            <small>仅复制知识库和工具开关，能力版本与默认助手独立配置。</small>
          )}
          <div key={copy}>
            <b>知识上下文</b>
            <Picker
              books={books}
              selected={[
                ...(origin?.libraries || []),
                ...(recommended?.libraries || []),
              ]}
            />
            <h3>环境工具</h3>
            <label className="choice">
              <input
                type="checkbox"
                name="search"
                defaultChecked={origin?.tools?.search ?? true}
              />
              允许 Agent 检索和阅读所选知识库
            </label>
            <label className="choice">
              <input
                type="checkbox"
                name="artifacts"
                defaultChecked={origin?.tools?.artifacts ?? false}
              />
              允许 Agent 经确认登记工作成果
            </label>
          </div>
          {!current?.active && (
            <label className="choice">
              <input type="checkbox" name="activate" />
              设为网页默认环境
            </label>
          )}
          <div className="inline">
            <button className="solid">保存工作环境</button>
            <button
              type="button"
              onClick={() => {
                edit(false);
                location.hash = current ? "environments/" + id : "environments";
              }}
            >
              取消
            </button>
          </div>
        </form>
      ) : (
        <>
          {desktop && (
            <section className="ec-top">
              <div className="line">
                <label>
                  查看环境
                  <select
                    aria-label="查看环境"
                    value={id}
                    onChange={(e) =>
                      (location.hash =
                        "environments/" + e.target.value + "/" + active)
                    }
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.active ? " · 网页默认" : ""}
                      </option>
                    ))}
                  </select>
                </label>
                {current!.active ? (
                  <span className="state done">网页默认</span>
                ) : (
                  <button
                    onClick={() => save("/contexts/" + id + "/activate", {})}
                  >
                    设为网页默认
                  </button>
                )}
              </div>
              <small>切换查看范围不会更改网页默认环境或 IDE 目录关联。</small>
              <div className="ec-summary">
                <span>
                  知识检索
                  <b>
                    {current!.tools?.search
                      ? selected.length + " 个库"
                      : "已关闭"}
                  </b>
                </span>
                <span>
                  成果登记
                  <b>{current!.tools?.artifacts ? "已启用" : "已关闭"}</b>
                </span>
                <span>
                  关联仓库<b>{current!.repository || "本地目录"}</b>
                </span>
                <a href={"#outputs/" + id}>环境成果 →</a>
              </div>
              <nav>
                {tabs.map(([k, label]) => (
                  <a
                    key={k}
                    aria-current={active === k ? "page" : undefined}
                    href={root + k}
                  >
                    {label}
                  </a>
                ))}
              </nav>
            </section>
          )}
          {show("connection") && (
            <div className="panel">
              <b className="inline">
                <GitBranch />
                {current!.repository || "本地目录"}
              </b>
              <p>{current!.description}</p>
              <small>
                {current!.last_seen
                  ? "最近核对环境 · " + current!.last_seen
                  : "尚无客户端核对记录"}
              </small>
              <div className="projecthelp">
                在 IDE 中告诉 Agent “将当前目录关联到 Supercoder 工作环境「
                {current!.name}」”。
                <small>
                  环境 ID　{current!.id} ·
                  解除关联时可说“解除当前目录的环境关联”。
                </small>
              </div>
              {!desktop && (
                <div className="inline wrap">
                  {current!.active ? (
                    <span className="state done">网页默认</span>
                  ) : (
                    <button
                      onClick={() => save("/contexts/" + id + "/activate", {})}
                    >
                      设为网页默认
                    </button>
                  )}
                  <a href={"#outputs/" + id}>查看环境成果 →</a>
                </div>
              )}
            </div>
          )}
          {show("resources") && state.environment_choices && (
            <EnvironmentResources
              key={current!.id}
              environment={desktop ? current!.name : undefined}
              id={current!.id}
              save={save}
            />
          )}
          {show("assistant") && state.assistants_enabled && (
            <EnvironmentAssistant desktop={desktop} project={current!.id} />
          )}
          {show("knowledge") && (
            <>
              {desktop && !current!.tools?.search && (
                <p className="projecthelp">
                  知识检索已关闭。下列选择仍会保留，启用检索后才会提供给 Agent。
                </p>
              )}
              <h2>知识上下文 · {selected.length}</h2>
              {current!.tools?.search &&
                selected.length > 0 &&
                search(selected)}
              <div className="panel">
                {selected.map((b) => (
                  <a key={b.id} className="item" href={"#lib/" + b.id + "/doc"}>
                    {b.owner} / {b.name}
                    <ChevronRight />
                  </a>
                ))}
                {!selected.length && <p>工作环境尚无可用知识库。</p>}
              </div>
              {!desktop && (
                <>
                  <h2>环境工具</h2>
                  <div className="panel">
                    知识检索与阅读 · {current!.tools?.search ? "启用" : "关闭"}
                    　　成果登记 · {current!.tools?.artifacts ? "启用" : "关闭"}
                  </div>
                </>
              )}
            </>
          )}
          {show("connection") && !current!.active && (
            <button
              className="removeProject"
              onClick={() =>
                confirm(
                  "删除工作环境？知识库和个人成果会保留，已关联的目录需要重新选择环境。",
                ) &&
                save("/contexts/" + id + "/delete", {}, () => "environments")
              }
            >
              删除工作环境
            </button>
          )}
        </>
      )}
    </>
  );
}
