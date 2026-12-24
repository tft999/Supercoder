import { useEffect, useState } from "react";
import {
  ArrowRight,
  ChevronRight,
  FolderKanban,
  Monitor,
  Search,
  Users,
  Plus,
} from "lucide-react";
import type { Row } from "./deskApi";
import "./spaceDesktop.css";

export function useDesktopSpace() {
  const [desktop, set] = useState(
    () => matchMedia("(min-width: 761px)").matches,
  );
  useEffect(() => {
    const m = matchMedia("(min-width: 761px)");
    const update = () => set(m.matches);
    m.addEventListener("change", update);
    return () => m.removeEventListener("change", update);
  }, []);
  return desktop;
}

export function projectEnvironments(state: Row, space: Row, project: Row) {
  return state.contexts.filter(
    (e: Row) => e.ipd?.team === space.id && e.ipd.project_id === project.id,
  );
}

export function ProjectIndex({
  space,
  state,
  memory,
}: {
  space: Row;
  state: Row;
  memory: Map<string, Row>;
}) {
  const key = state.user + "/projects/" + space.id;
  const [query, search] = useState<string>(memory.get(key)?.query || "");
  const [status, filter] = useState<string>(memory.get(key)?.status || "");
  useEffect(() => {
    memory.set(key, { query, status });
  }, [memory, key, query, status]);
  const projects: Row[] = space.projects || [];
  const root = "#space/" + space.id + "/ipd/";
  const visible = projects.filter((p) => {
    const stage = p.enabled ? p.status : "已关闭";
    return (
      (!status || status === stage) &&
      [p.name, p.manager, p.phase, p.stack, ...(p.repositories || [])]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase())
    );
  });
  return (
    <section className="wb-box sd-projects">
      <div className="line">
        <h2>
          <FolderKanban />
          空间项目 · {projects.length}
        </h2>
        {space.role === "lead" && (
          <a className="solid" href={root + "new"}>
            <Plus />
            新建项目
          </a>
        )}
      </div>
      {projects.length > 0 && (
        <div className="sd-search">
          <label>
            <Search />
            <input
              type="search"
              aria-label="搜索空间项目"
              placeholder="项目、负责人、阶段或仓库"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <select
            aria-label="筛选项目状态"
            value={status}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">全部状态</option>
            {[
              "筹备",
              "进行中",
              "暂停",
              "已完成",
              "已归档",
              ...(space.role === "lead" ? ["已关闭"] : []),
            ].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </div>
      )}
      {visible.length > 0 && (
        <div className="sd-columns sd-labels">
          <span>项目 / 负责人</span>
          <span>阶段与状态</span>
          <span>我的环境</span>
        </div>
      )}
      {visible.map((p) => {
        const envs = projectEnvironments(state, space, p);
        return (
          <a className="sd-columns sd-project" key={p.id} href={root + p.id}>
            <span>
              <b>{p.name}</b>
              <small>
                {p.manager}
                {p.manager === state.user ? "（我）" : ""}
                {p.stack ? " · " + p.stack : ""}
              </small>
            </span>
            <span>
              <span
                className="sd-status"
                data-status={p.enabled ? p.status : "已关闭"}
              >
                {p.enabled ? p.status : "已关闭"}
              </span>
              {p.enabled && <small>{p.phase}阶段</small>}
            </span>
            <span>
              {!p.enabled || p.status === "已归档"
                ? "—"
                : envs.length === 0
                  ? "未关联"
                  : envs.length === 1
                    ? envs[0].name
                    : envs.length + " 个环境"}
            </span>
            <ChevronRight />
          </a>
        );
      })}
      {!projects.length ? (
        <p>空间中暂无项目。项目沿用本空间的成员和资源权限。</p>
      ) : (
        !visible.length && (
          <div className="line">
            <p>没有符合条件的项目。</p>
            <button
              onClick={() => {
                search("");
                filter("");
              }}
            >
              清除筛选
            </button>
          </div>
        )
      )}
    </section>
  );
}

export function SpacePeople({
  space,
  state,
  roleName,
}: {
  space: Row;
  state: Row;
  roleName: (role: string) => string;
}) {
  const members: Row[] = [...space.members].sort(
    (a, b) =>
      Number(b.username === space.owner) - Number(a.username === space.owner),
  );
  const pending = space.pending.filter((r: Row) => r.kind === "apply");
  return (
    <section className="wb-box sd-people">
      <h2>
        <Users />
        空间成员 · {space.members.length}
        <a href={"#space/" + space.id + "/members"}>
          成员与权限 <ArrowRight />
        </a>
      </h2>
      {members.slice(0, 4).map((m) => {
        const count = (space.projects || []).filter(
          (p: Row) =>
            p.manager === m.username && p.enabled && p.status !== "已归档",
        ).length;
        return (
          <div className="wb-entry" key={m.username}>
            <span className="avatar">{m.username[0]}</span>
            <span>
              {m.username}
              {m.username === state.user ? "（我）" : ""}
              <small>
                {m.username === space.owner ? "空间所有者" : roleName(m.role)}
                {count > 0 && " · 负责 " + count + " 个项目"}
              </small>
            </span>
          </div>
        );
      })}
      {members.length > 4 && (
        <a className="wb-more" href={"#space/" + space.id + "/members"}>
          查看其他 {members.length - 4} 位成员
        </a>
      )}
      {pending.length > 0 && (
        <a className="wb-more" href={"#space/" + space.id + "/members"}>
          待审核加入申请 · {pending.length} <ChevronRight />
        </a>
      )}
    </section>
  );
}

export function ProjectHeader({
  space,
  state,
  project,
}: {
  space: Row;
  state: Row;
  project: Row;
}) {
  const root = "#space/" + space.id + "/";
  const envs: Row[] = projectEnvironments(state, space, project);
  return (
    <section className="sd-project-head">
      <div className="line">
        <div>
          <a href={root + "overview"}>
            {space.name} <ChevronRight />
          </a>
          <h2>{project.name}</h2>
        </div>
        <select
          aria-label="切换空间项目"
          value={project.id}
          onChange={(e) => (location.hash = root + "ipd/" + e.target.value)}
        >
          {space.projects.map((p: Row) => (
            <option key={p.id} value={p.id}>
              {p.name} · {p.enabled ? p.status : "已关闭"}
            </option>
          ))}
        </select>
      </div>
      <div className="sd-facts">
        <a href={root + "members"}>
          <Users />
          项目负责人 · {project.manager}
        </a>
        <a href={root + "books"}>
          空间知识库 <ChevronRight />
        </a>
        {state.skills_enabled && (
          <a href={root + "skills"}>
            空间能力 <ChevronRight />
          </a>
        )}
        {envs.map((e) => (
          <a key={e.id} href={"#environments/" + e.id}>
            <Monitor />
            {e.name}
          </a>
        ))}
      </div>
    </section>
  );
}
