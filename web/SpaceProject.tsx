import {
  ProjectHeader,
  useDesktopSpace,
  projectEnvironments,
} from "./SpaceDesktop";
import { SpaceReview } from "./SpaceReview";
import { useState } from "react";
import { api, type Row } from "./deskApi";
import { CapabilityDetail } from "./TeamSkills";
import { types } from "./Capabilities";
import { Recommendations } from "./Projects";
import "./spaceProject.css";

const phases = ["概念", "计划", "开发", "验证", "发布", "生命周期"];
const focus = [
  "明确目标用户、需求范围和可行性",
  "确定交付计划、技术方案和风险",
  "实现功能并完成开发自测",
  "验证需求覆盖、质量和发布条件",
  "检查交付物、上线和回退方案",
  "跟踪使用反馈、维护与改进",
];
type Props = {
  space: Row;
  state: Row;
  books: Row[];
  refresh: () => void;
  save: (url: string, body: Row, next?: (r: Row) => string) => void;
};

export function SpaceProject({
  projectId,
  ...props
}: Props & { projectId?: string }) {
  const desktop = useDesktopSpace();
  const { space } = props,
    projects: Row[] = space.projects || [];
  const root = "space/" + space.id + "/ipd/";
  const lead = space.role === "lead",
    creating = projectId === "new" && lead;
  const p = projectId
    ? projects.find((item) => item.id === projectId)
    : projects.length === 1
      ? projects[0]
      : undefined;
  return (
    <div className="ipd">
      {desktop && (p || creating) ? (
        <a href={"#space/" + space.id + "/ipd/list"}>← 全部空间项目</a>
      ) : (
        (projects.length > 0 || creating) && (
          <section className="panel">
            <div className="line">
              <h2>空间项目 · {projects.length}</h2>
              {lead && !creating && (
                <a className="outline" href={"#" + root + "new"}>
                  新建项目
                </a>
              )}
            </div>
            <div className="inline wrap">
              {projects.map((item) => (
                <a
                  key={item.id}
                  aria-current={p?.id === item.id ? "page" : undefined}
                  className={p?.id === item.id ? "solid" : "outline"}
                  href={"#" + root + item.id}
                >
                  {item.name} ·{" "}
                  {item.enabled ? item.phase + " / " + item.status : "已关闭"}
                </a>
              ))}
            </div>
          </section>
        )
      )}
      {desktop && p && (
        <ProjectHeader project={p} state={props.state} space={space} />
      )}
      {p || creating || (!projects.length && lead && !projectId) ? (
        <ProjectDetails
          key={(p?.id || "new") + "-" + p?.revision}
          {...props}
          space={{ ...space, ipd: p }}
          creating={creating}
        />
      ) : (
        <p>
          {projectId
            ? "项目不存在或不可访问，请重新选择。"
            : "请选择要查看的项目。"}
        </p>
      )}
    </div>
  );
}

function ProjectDetails({
  space,
  state,
  books,
  save,
  refresh,
  creating,
}: Props & { creating: boolean }) {
  const desktop = useDesktopSpace();
  const p = space.ipd,
    lead = space.role === "lead",
    enabled = p?.enabled;
  const [edit, open] = useState(creating),
    [detail, show] = useState<Row>(),
    [error, fail] = useState("");
  const root = "/spaces/" + space.id;
  const query = p ? "?project_id=" + encodeURIComponent(p.id) : "";
  const groups: Row[] = Array.from(
    new Map<string, Row>(
      state.recommendations
        .filter((g: Row) => g.team === space.id)
        .map((g: Row) => [g.repository, g]),
    ).values(),
  );
  const repos: string[] =
    p?.repositories || (creating ? [] : groups).map((g) => g.repository);
  const canEdit = lead || p?.manager === state.user;
  const phase = p?.phase || phases[0];
  const archived = p?.status === "已归档";
  const dis = !lead;
  const environments: Row[] = p ? projectEnvironments(state, space, p) : [];
  const config = {
    revision: p?.revision || 0,
    manager: p?.manager || space.owner,
    goal: p?.goal || "",
    stack: p?.stack || "",
    start: p?.start || null,
    finish: p?.finish || null,
    repositories: repos,
    phase,
    status: p?.status || "筹备",
  };
  return (
    <div className="ipd">
      {error && <p role="alert">{error}</p>}
      {detail && (
        <CapabilityDetail
          detail={detail}
          refresh={refresh}
          close={() => show(undefined)}
        />
      )}
      {!edit && !enabled && (
        <section className="panel">
          <h2>在这个空间管理项目</h2>
          <p>
            沿用当前成员、权限和资料。开启后可追踪 IPD
            阶段、关联代码仓库，向成员推荐当前阶段的能力。
          </p>
          <button className="solid" onClick={() => open(true)}>
            启用项目管理
          </button>
        </section>
      )}
      {edit && (
        <form
          className="panel"
          onSubmit={(e) => {
            e.preventDefault();
            const d = new FormData(e.currentTarget);
            save(
              root + (p ? "/ipd" + query : "/projects"),
              {
                ...config,
                name: lead ? d.get("name") : p.name,
                enabled: true,
                ...(lead
                  ? {
                      manager: d.get("manager"),
                      goal: d.get("goal"),
                      stack: d.get("stack"),
                      start: d.get("start") || null,
                      finish: d.get("finish") || null,
                      repositories: String(d.get("repositories"))
                        .split(/\n/)
                        .filter(Boolean),
                    }
                  : {}),
                phase: d.get("phase"),
                status: d.get("status"),
                note: d.get("note"),
              },
              (r) => "space/" + space.id + "/ipd/" + r.project_id,
            );
          }}
        >
          <div className="line">
            <h2>
              {creating ? "新建项目" : enabled ? "调整项目" : "启用项目管理"}
            </h2>
            <button
              type="button"
              onClick={() =>
                creating
                  ? (location.hash =
                      "space/" + space.id + (desktop ? "/ipd/list" : "/ipd"))
                  : open(false)
              }
            >
              取消
            </button>
          </div>
          {desktop && (
            <small>所属空间 · {space.name}　项目沿用空间成员与资源权限。</small>
          )}
          <div className="ipd-fields">
            {lead && (
              <label>
                项目名称
                <input
                  name="name"
                  required
                  maxLength={100}
                  defaultValue={p?.name || (creating ? "" : space.name)}
                />
              </label>
            )}
            <label>
              IPD 阶段
              <select name="phase" defaultValue={phase}>
                {phases.map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
            </label>
            <label>
              项目状态
              <select name="status" defaultValue={config.status}>
                {["筹备", "进行中", "暂停", "已完成"].map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
            </label>
            <label>
              项目负责人
              <select
                name="manager"
                disabled={dis}
                defaultValue={config.manager}
              >
                {space.members
                  .filter((m: Row) => m.role !== "viewer")
                  .map((m: Row) => (
                    <option key={m.username}>{m.username}</option>
                  ))}
              </select>
            </label>
          </div>
          {lead && (
            <>
              <label>
                项目目标
                <input
                  name="goal"
                  maxLength={400}
                  defaultValue={config.goal}
                  placeholder="例如，完成车速信号解析与边界验证"
                />
              </label>
              <div className="ipd-fields">
                <label>
                  技术栈
                  <input
                    name="stack"
                    maxLength={160}
                    defaultValue={config.stack}
                    placeholder="C++、CAN、DBC"
                  />
                </label>
                <label>
                  开始日期
                  <input type="date" name="start" defaultValue={p?.start} />
                </label>
                <label>
                  计划结束
                  <input type="date" name="finish" defaultValue={p?.finish} />
                </label>
              </div>
              <label>
                Git 仓库 · 每行一个，可留空
                <textarea
                  rows={3}
                  name="repositories"
                  defaultValue={repos.join("\n")}
                  placeholder="git.example.com/vehicle/can-parser"
                />
              </label>
              <small>
                支持 HTTPS 与
                SSH。移除仓库会解除对应工作环境的空间关联，保留个人配置。
              </small>
            </>
          )}
          <label>
            变更说明
            <input
              name="note"
              maxLength={400}
              placeholder="切换阶段或状态时必填，记录评审结论或原因"
            />
          </label>
          <div className="line">
            <button className="solid">
              {creating ? "创建项目" : enabled ? "保存变更" : "确认启用"}
            </button>
            {lead && enabled && (
              <button
                type="button"
                onClick={() => {
                  if (
                    confirm(
                      "关闭项目管理并解除工作环境关联？保留历史、资料和个人配置。",
                    )
                  )
                    save(root + "/ipd" + query, { ...config, enabled: false });
                }}
              >
                关闭项目管理
              </button>
            )}
          </div>
        </form>
      )}
      {enabled && !edit && (
        <>
          <section className="panel">
            <div className="line">
              <h2>
                {phase}阶段 · {p.status}
              </h2>
              {canEdit && !archived && (
                <button className="outline" onClick={() => open(true)}>
                  {lead ? "项目设置与阶段调整" : "调整阶段"}
                </button>
              )}
            </div>
            <ol className="ipd-track">
              {phases.map((k, i) => (
                <li key={k} aria-current={phase === k ? "step" : undefined}>
                  <span>0{i + 1}</span> {k}
                </li>
              ))}
            </ol>
            <p>
              {archived
                ? "阶段推荐已停止。空间知识库和能力仍可使用。"
                : focus[phases.indexOf(phase)]}
            </p>
            {p.goal && <p>目标　{p.goal}</p>}
            <small>
              {!desktop && "负责人 " + p.manager + "　"}
              {p.stack && "技术栈 · " + p.stack}　
              {(p.start || p.finish) &&
                (p.start || "待定") + " 至 " + (p.finish || "待定")}
            </small>
          </section>
          <SpaceReview
            key={p.id + "-" + p.revision}
            space={space}
            refresh={refresh}
          />
          {!archived && (
            <>
              <div className="ipd-grid">
                <section className="panel">
                  <h3>{desktop ? "我的工作环境" : "工作环境"}</h3>
                  <small>
                    首次关联会采用仓库推荐的知识库，已有环境保留个人选择。
                  </small>
                  {(repos.length ? repos : [""]).map((repo) => {
                    const linked = environments.filter(
                      (x) => (x.repository || "") === repo,
                    );
                    return (
                      <div className="ipd-row" key={repo}>
                        <div>
                          {repo || "本地目录"}
                          <small>
                            {groups.find((g) => g.repository === repo)
                              ?.libraries.length || 0}{" "}
                            个推荐库
                          </small>
                        </div>
                        {linked.length ? (
                          <div className="sd-links">
                            {linked.map((current) => (
                              <a
                                key={current.id}
                                href={"#environments/" + current.id}
                              >
                                {desktop ? current.name : "查看环境"} →
                              </a>
                            ))}
                          </div>
                        ) : (
                          <button
                            className="outline"
                            onClick={() =>
                              save(
                                root + "/work-environment" + query,
                                { repository: repo, revision: p.revision },
                                (r) => "environments/" + r.id,
                              )
                            }
                          >
                            关联到工作台
                          </button>
                        )}
                      </div>
                    );
                  })}
                </section>
                <section className="panel">
                  <h3>阶段推荐</h3>
                  <small>
                    按发布版本的适用阶段匹配，也可由空间负责人指定。
                  </small>
                  {p.suggestions.map((r: Row) => (
                    <button
                      className="ipd-row"
                      key={r.id}
                      onClick={async () => {
                        if (r.kind === "knowledge") {
                          location.hash = "lib/" + r.id + "/doc";
                          return;
                        }
                        try {
                          show(await api("/skills?sid=" + r.id));
                        } catch (e: any) {
                          fail(e.message);
                        }
                      }}
                    >
                      <div>
                        {r.name}
                        <small>
                          {types[r.kind]}
                          {r.version ? " · v" + r.version : ""} ·{" "}
                          {r.picked ? "空间指定" : "阶段匹配"}
                          {desktop &&
                            r.source_name &&
                            " · " +
                              (r.external
                                ? "引用自 " + r.source_name
                                : "本空间")}
                        </small>
                      </div>
                      查看 →
                    </button>
                  ))}
                  {lead && p.options.length > 0 && (
                    <details className="ipd-picks">
                      <summary>指定{phase}阶段资源</summary>
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          save(root + "/ipd/picks" + query, {
                            revision: p.revision,
                            resources: new FormData(e.currentTarget).getAll(
                              "resources",
                            ),
                          });
                        }}
                      >
                        {p.options.map((r: Row) => (
                          <label className="choice" key={r.id}>
                            <input
                              type="checkbox"
                              name="resources"
                              value={r.id}
                              defaultChecked={!!r.picked}
                            />
                            {types[r.kind]} · {r.name}
                            {desktop && r.external
                              ? " · 引用自 " + r.source_name
                              : ""}
                            {r.matched ? "（已自动匹配）" : ""}
                          </label>
                        ))}
                        <button className="outline">保存指定资源</button>
                      </form>
                    </details>
                  )}
                  {!p.suggestions.length && (
                    <p>
                      暂无匹配资源。
                      <a href={"#space/" + space.id + "/skills"}>
                        浏览空间能力 →
                      </a>
                    </p>
                  )}
                </section>
              </div>
              {lead && (
                <Recommendations
                  space={space}
                  books={books}
                  groups={groups}
                  save={save}
                />
              )}
            </>
          )}
        </>
      )}
      {!edit && p?.history?.length > 0 && (
        <details className="panel">
          <summary>变更记录 · {p.history.length}</summary>
          {p.history.map((e: Row) => (
            <div className="ipd-row" key={e.revision}>
              <div>
                {e.action} · {e.phase} · {e.status}
                <small>{e.note}</small>
              </div>
              <small>
                {e.actor} · {e.created}
              </small>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
