import { useDesktopSpace } from "./SpaceDesktop";
import { useState } from "react";
import { Copy, Plus, Users, LockKeyhole, ArrowRight } from "lucide-react";

type Row = Record<string, any>;
type Save = (path: string, data: Row, next?: (r: Row) => string) => void;
export const roleName = (r: string) =>
  (
    ({
      owner: "所有者",
      lead: "负责人",
      member: "成员",
      viewer: "访客",
      reader: "引用 · 只读",
      contribute: "引用 · 可投稿",
    }) as Record<string, string>
  )[r];

export function Requests({
  requests,
  save,
  incoming = false,
}: {
  requests: Row[];
  save: Save;
  incoming?: boolean;
}) {
  if (!requests.length) return null;
  return (
    <>
      <h2>{incoming ? "我的邀请与申请" : "待处理的邀请与申请"}</h2>
      <div className="panel">
        {requests.map((r) => {
          const canAccept = incoming ? r.kind === "invite" : r.kind === "apply";
          const decide = (accept: boolean) =>
            save(
              "/requests/" + r.id,
              { accept },
              incoming && accept ? () => "space/" + r.space : undefined,
            );
          return (
            <div className="item" key={r.id}>
              <span>
                <b>{incoming ? r.name : r.username}</b>
                <small>
                  {r.kind === "invite" ? r.sender + " 发出的邀请" : "申请加入"}{" "}
                  · {roleName(r.role)}
                </small>
              </span>
              {canAccept && (
                <button className="solid" onClick={() => decide(true)}>
                  {incoming ? "接受邀请" : "批准加入"}
                </button>
              )}
              <button onClick={() => decide(false)}>
                {canAccept ? "拒绝" : "撤回"}
              </button>
            </div>
          );
        })}
      </div>
    </>
  );
}

export function Directory({
  state,
  shared,
  inbox,
  save,
}: {
  state: Row;
  shared: Row[];
  inbox: Row[];
  save: Save;
}) {
  const desktop = useDesktopSpace();
  const [query, search] = useState("");
  const list = shared.filter(
    (s) =>
      !desktop ||
      [s.name, s.owner, ...(s.projects || []).map((p: Row) => p.name)]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  return (
    <div className={desktop ? "sd-directory" : undefined}>
      <h1>共享空间</h1>
      <div className="spaceforms">
        <form
          className="panel"
          onSubmit={(e) => {
            e.preventDefault();
            save(
              "/spaces",
              { name: new FormData(e.currentTarget).get("name") },
              (r) => "space/" + r.id + (desktop ? "/overview" : ""),
            );
          }}
        >
          <h3>
            <Users />
            创建空间
          </h3>
          <input
            name="name"
            placeholder="共享空间名称"
            required
            maxLength={80}
          />
          <button className="solid">
            <Plus />
            新建共享空间
          </button>
        </form>
        <form
          className="panel"
          onSubmit={(e) => {
            e.preventDefault();
            const id = String(new FormData(e.currentTarget).get("id")).trim();
            save("/spaces/" + encodeURIComponent(id) + "/apply", {});
          }}
        >
          <h3>申请加入</h3>
          <input
            name="id"
            pattern="[a-zA-Z0-9_]+"
            required
            placeholder="向空间成员获取空间 ID"
          />
          <button className="outline">提交申请</button>
        </form>
      </div>
      <Requests requests={inbox} save={save} incoming />
      <div className="sd-joined">
        <div className="line">
          <h2>我加入的空间{desktop && " · " + shared.length}</h2>
          {desktop && (
            <input
              aria-label="搜索共享空间"
              type="search"
              placeholder="空间、所有者或项目名称"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          )}
        </div>
        <div className="panel">
          {list.map((s) => (
            <a
              className="item"
              key={s.id}
              href={"#space/" + s.id + "/overview"}
            >
              {desktop && <b className="avatar">{s.name[0]}</b>}
              <span>
                {s.name}
                {desktop && <small>所有者 · {s.owner}</small>}
              </span>
              {desktop && (
                <small>
                  {s.projects?.filter((p: Row) => p.enabled).length || 0}{" "}
                  个项目　
                  {state.books.filter((b: Row) => b.team === s.id).length}{" "}
                  个自有库
                </small>
              )}
              <small>
                {s.members.length} 人 ·{" "}
                {desktop && state.user === s.owner
                  ? "所有者"
                  : roleName(s.role)}
              </small>
              <ArrowRight />
            </a>
          ))}
          {!shared.length && <p>尚未加入共享空间。你的私人笔记仅自己可见。</p>}
          {!!shared.length && !list.length && <p>没有匹配的空间。</p>}
        </div>
      </div>
    </div>
  );
}

export function Members({
  space,
  user,
  save,
}: {
  space: Row;
  user: string;
  save: Save;
}) {
  const desktop = useDesktopSpace();
  const [q, search] = useState("");
  const projects: Row[] = space.projects || [];
  const managed = (name: string) =>
    projects.filter((p) => p.manager === name && p.status !== "已归档");
  const members = space.members.filter(
    (m: Row) =>
      !desktop ||
      [m.username, ...managed(m.username).map((p) => p.name)]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  const owner = space.owner === user,
    lead = space.role === "lead",
    prefix = "/spaces/" + space.id;
  const update = (username: string, role: string) => {
    const affected = managed(username);
    let message =
      role === "remove"
        ? username === user
          ? "退出此空间？你已贡献的资料将保留在空间内。"
          : "移除 " + username + "？"
        : "";
    if (desktop && affected.length && ["viewer", "remove"].includes(role)) {
      message +=
        (message ? "" : "将 " + username + " 改为访客？") +
        "\n" +
        affected.map((p) => "「" + p.name + "」").join("、") +
        "将移交给空间所有者 " +
        space.owner +
        "。";
    }
    if (message && !confirm(message)) return;
    save(
      prefix + "/member",
      { username, role },
      username === user ? () => "spaces" : undefined,
    );
  };
  const [copied, set] = useState(false);
  return (
    <>
      <div className="line">
        <h2>空间成员 · {space.members.length}</h2>
        <button
          title="复制空间 ID"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(space.id);
              set(true);
            } catch {
              prompt("复制空间 ID", space.id);
            }
          }}
        >
          <Copy />
          {copied ? "已复制" : space.id}
        </button>
      </div>
      {lead && (
        <form
          className="inline"
          onSubmit={(e) => {
            e.preventDefault();
            save(
              prefix + "/invite",
              Object.fromEntries(new FormData(e.currentTarget)),
            );
          }}
        >
          <input name="username" required placeholder="已有平台账号" />
          <select name="role" aria-label="邀请角色">
            <option value="member">成员</option>
            <option value="viewer">访客（只读）</option>
          </select>
          <button className="solid">发送邀请</button>
        </form>
      )}
      {desktop && (
        <div className="line sd-member-search">
          <small>
            空间角色决定资源权限。项目负责人可调整所负责项目的阶段。
          </small>
          <input
            type="search"
            aria-label="搜索空间成员"
            placeholder="成员账号或负责的项目"
            value={q}
            onChange={(e) => search(e.target.value)}
          />
        </div>
      )}
      <div className="panel">
        {!members.length && <p>没有匹配的成员。</p>}
        {members.map((m: Row) => (
          <div className="item" key={m.username}>
            <span>
              {m.username}
              {m.username === user ? "（我）" : ""}
              {desktop && managed(m.username).length > 0 && (
                <small className="sd-responsible">
                  负责项目
                  {managed(m.username).map((p) => (
                    <a key={p.id} href={"#space/" + space.id + "/ipd/" + p.id}>
                      {p.name}
                      {!p.enabled ? "（已关闭）" : ""}
                    </a>
                  ))}
                </small>
              )}
            </span>
            {m.username === space.owner ? (
              <small>所有者</small>
            ) : lead && m.username !== user && (owner || m.role !== "lead") ? (
              <>
                <select
                  aria-label={m.username + " 的角色"}
                  value={m.role}
                  onChange={(e) => update(m.username, e.target.value)}
                >
                  <option value="viewer">访客</option>
                  <option value="member">成员</option>
                  {owner && <option value="lead">负责人</option>}
                </select>
                {owner && (
                  <button
                    onClick={() =>
                      confirm(
                        "将空间转让给 " +
                          m.username +
                          "？你会变成普通成员，尚未接受的个人邀请将撤销。",
                      ) && save(prefix + "/transfer", { username: m.username })
                    }
                  >
                    转让
                  </button>
                )}
                <button onClick={() => update(m.username, "remove")}>
                  移除
                </button>
              </>
            ) : (
              <small>{roleName(m.role)}</small>
            )}
          </div>
        ))}
      </div>
      <Requests requests={space.pending} save={save} />
      {!owner && (
        <button onClick={() => update(user, "remove")}>退出空间</button>
      )}
    </>
  );
}

export function Contribute({
  expanded = false,
  checkedVersion = false,
  books,
  item,
  save,
}: {
  expanded?: boolean;
  checkedVersion?: boolean;
  books: Row[];
  item: Row;
  save: Save;
}) {
  const copies: Row[] = expanded ? item.contributions || [] : [];
  const destinations = books.filter(
    (b) =>
      b.kind === "shared" &&
      !copies.some((c) => c.library === b.id) &&
      b.options.category === "document" &&
      (b.role === "lead" || (b.role === "member" && b.options.members_upload)),
  );
  const [id, select] = useState<string>(destinations[0]?.id || "");
  const selected = destinations.find((b) => b.id === id);
  return (
    <details
      className={expanded ? "contribute rt-contribute" : "contribute"}
      open={expanded}
    >
      <summary>
        <LockKeyhole />
        私人文档 · 贡献到共享空间
      </summary>
      <p>
        只复制这份文档。接收空间及其获授权的其他空间可以阅读副本。原文和个人
        Wiki 仍留在个人空间。
      </p>
      {copies.map((c) => {
        const target = books.find((b) => b.id === c.library);
        return (
          target && (
            <a key={c.id} href={"#lib/" + c.library + "/doc/" + c.id}>
              查看副本 · {target.owner} / {target.name} · v{c.version}{" "}
              <ArrowRight />
            </a>
          )
        );
      })}
      {expanded && selected && (
        <div>
          将复制「{item.title}」{checkedVersion ? " v" + item.version : ""}{" "}
          的完整正文到 {selected.owner} / {selected.name}。
        </div>
      )}
      {destinations.length ? (
        <form
          className="inline"
          onSubmit={(e) => {
            e.preventDefault();
            const library = new FormData(e.currentTarget).get("library");
            const target = destinations.find((b) => b.id === library)!;
            if (
              confirm(
                "确认将全文复制到 " +
                  target.owner +
                  " / " +
                  target.name +
                  "？退出空间不会撤回副本。",
              )
            )
              save(
                "/" + item.library + "/contribute/" + item.id,
                {
                  library,
                  ...(checkedVersion ? { version: item.version } : {}),
                },
                (r) => "lib/" + library + "/doc/" + r.id,
              );
          }}
        >
          <select
            aria-label="贡献目标库"
            name="library"
            value={id}
            onChange={(e) => select(e.target.value)}
          >
            {destinations.map((b) => (
              <option key={b.id} value={b.id}>
                {b.owner} / {b.name}
              </option>
            ))}
          </select>
          <button className="solid">贡献副本</button>
        </form>
      ) : copies.length ? (
        <p>暂无其他可投稿的共享知识库。</p>
      ) : (
        <a href="#spaces">请先加入有投稿权限的共享空间</a>
      )}
    </details>
  );
}
