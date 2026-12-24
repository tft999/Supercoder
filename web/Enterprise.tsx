import { useDesktopSpace } from "./SpaceDesktop";
import { useState } from "react";
import { type Row } from "./deskApi";
import { useRemote } from "./Quality";
const names: Row = {
  disable: "停用并交接",
  restore: "恢复账号",
  promote: "设为管理员",
  demote: "移除管理员",
  revoke: "退出全部设备",
};
export function Enterprise({
  user,
  center,
}: {
  user: string;
  center?: boolean;
}) {
  const desktop = useDesktopSpace();
  const { data: d, error, busy, act } = useRemote("/admin");
  const [tab, select] = useState("员工"),
    [filter, query] = useState(""),
    [operation, setOperation] = useState(""),
    [target, choose] = useState<Row>(),
    [done, notify] = useState("");
  if (!d) return <p>{error || "正在读取…"}</p>;
  const accounts: Row[] = d.accounts;
  const match = (s: string) =>
    s.toLowerCase().includes(filter.trim().toLowerCase());
  const owned = (name: string) =>
    d.spaces.filter((s: Row) => s.owner === name && s.username === name);
  async function send(url: string, body: Row) {
    notify("");
    if (await act("/admin/" + url, body)) {
      choose(undefined);
      notify("操作完成");
    }
  }
  const calls = d.usage
    .filter((r: Row) => r.day === d.today)
    .reduce((n: number, r: Row) => n + r.calls, 0);
  return (
    <div className="ops">
      <div className="line">
        <h1>企业管理</h1>
        {desktop && center ? (
          <a href="#reviews/market">市场审核 →</a>
        ) : (
          <a href="#market/admin">市场审核 →</a>
        )}
      </div>
      <div className="sg-tabs">
        {["员工", "审计记录", "模型用量", "任务与备份"].map((t) => (
          <button
            key={t}
            onClick={() => {
              select(t);
              query("");
              setOperation("");
              choose(undefined);
              notify("");
            }}
            aria-pressed={tab === t}
          >
            {t}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {done && <p role="status">{done}</p>}
      <fieldset disabled={busy}>
        {["员工", "审计记录"].includes(tab) && (
          <div className="op-row">
            <input
              type="search"
              value={filter}
              onChange={(e) => query(e.target.value)}
              placeholder="搜索账号、空间或操作"
            />
            {desktop && tab === "审计记录" && (
              <select
                aria-label="筛选操作类型"
                value={operation}
                onChange={(e) => setOperation(e.target.value)}
              >
                <option value="">全部操作</option>
                {Array.from(new Set<string>(d.audit.map((a: Row) => a.action)))
                  .sort()
                  .map((name) => (
                    <option key={name}>{name}</option>
                  ))}
              </select>
            )}
            {tab === "员工" && (
              <button
                className="solid"
                onClick={() => choose({ action: "create" })}
              >
                添加员工
              </button>
            )}
          </div>
        )}
        {tab === "员工" && (
          <>
            {target && (
              <form
                className="op-card"
                key={target.username + target.action}
                onSubmit={(e) => {
                  e.preventDefault();
                  const values = Object.fromEntries(
                    new FormData(e.currentTarget),
                  );
                  if (target.action === "create") {
                    send("create", values);
                    return;
                  }
                  const { reason, ...transfer } = values;
                  send("account", { ...target, reason, transfer });
                }}
              >
                <h3>
                  {target.action === "create"
                    ? "添加员工"
                    : names[target.action] + " · " + target.username}
                </h3>
                {target.action === "create" ? (
                  <div className="op-row">
                    <input
                      name="username"
                      required
                      placeholder="账号"
                      autoComplete="off"
                    />
                    <input
                      name="password"
                      required
                      type="password"
                      minLength={10}
                      autoComplete="new-password"
                      placeholder="初始密码，至少 10 位"
                    />
                  </div>
                ) : (
                  <>
                    <p>
                      {target.action === "disable"
                        ? "将退出全部设备，移除所有共享空间成员资格和个人启用记录。保留个人资料，恢复账号不会还原权限。"
                        : "本次操作将撤销该账号所有已登录设备的令牌。"}
                    </p>
                    {desktop && target.action === "disable" && (
                      <div className="rc-impact">
                        <b>
                          停用影响 · 需交接 {owned(target.username).length}{" "}
                          个空间
                        </b>
                        <p>
                          撤销{" "}
                          {
                            accounts.find((a) => a.username === target.username)
                              ?.devices
                          }{" "}
                          个有效令牌，取消待处理的邀请和申请。进行中的反馈将退回待处理。
                        </p>
                        {d.spaces
                          .filter((m: Row) => m.username === target.username)
                          .map((m: Row) => (
                            <div key={m.id}>
                              {m.name} ·{" "}
                              {m.owner === target.username
                                ? "交接所有权"
                                : "移除成员资格"}
                            </div>
                          ))}
                      </div>
                    )}
                    {target.action === "disable" &&
                      owned(target.username).map((s: Row) => (
                        <label key={s.id}>
                          {s.name} · 交接给
                          <select required name={s.id}>
                            <option value="">请选择在职成员</option>
                            {d.spaces
                              .filter(
                                (m: Row) =>
                                  m.id === s.id &&
                                  m.username !== target.username,
                              )
                              .map((m: Row) => (
                                <option key={m.username}>{m.username}</option>
                              ))}
                          </select>
                          <small>
                            没有合适成员时，请先邀请接任人加入空间。
                          </small>
                        </label>
                      ))}
                    <input
                      required
                      maxLength={200}
                      name="reason"
                      placeholder="请填写操作原因，写入审计记录"
                    />
                  </>
                )}
                <div className="op-row">
                  <button type="button" onClick={() => choose(undefined)}>
                    取消
                  </button>
                  <button type="submit" className="solid">
                    确认{names[target.action] || "添加"}
                  </button>
                </div>
              </form>
            )}
            {accounts
              .map((u): Row => ({
                ...u,
                teams: d.spaces
                  .filter((v: Row) => v.username === u.username)
                  .map((v: Row) => v.name),
              }))
              .filter((u) => match([u.username, ...u.teams].join(" ")))
              .map((u) => (
                <div className="op-card line" key={u.username}>
                  <div>
                    <b>{u.username}</b>　
                    <small>
                      {u.disabled
                        ? "已停用"
                        : u.role === "admin"
                          ? "管理员"
                          : "员工"}{" "}
                      · {u.devices} 个有效令牌
                    </small>
                    <p>{u.teams.join(" · ") || "未加入共享空间"}</p>
                  </div>
                  {user !== u.username && (
                    <div className="op-row">
                      {(u.disabled
                        ? ["restore"]
                        : [
                            "revoke",
                            u.role === "admin" ? "demote" : "promote",
                            "disable",
                          ]
                      ).map((action) => (
                        <button
                          key={action}
                          onClick={() => {
                            choose({ username: u.username, action });
                            notify("");
                            window.scrollTo(0, 0);
                          }}
                        >
                          {names[action]}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))}
          </>
        )}
        {tab === "审计记录" && (
          <>
            <small>最近 300 条账号、成员、共享、能力资源、市场和运维操作</small>
            {d.audit
              .filter(
                (a: Row) =>
                  (!desktop || !operation || a.action === operation) &&
                  match(Object.values(a).join(" ")),
              )
              .map((a: Row, i: number) => (
                <div className="op-card line" key={i}>
                  <div>
                    <b>{a.action}</b>　{a.target}
                    <p>{a.detail}</p>
                  </div>
                  <small>
                    {a.actor} · {a.created}
                  </small>
                </div>
              ))}
          </>
        )}
        {tab === "模型用量" && (
          <>
            <form
              className="op-card"
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                send("limits", {
                  off: f.has("off"),
                  cap: Number(f.get("cap")),
                });
              }}
            >
              <h3>知识服务 · SiliconFlow</h3>
              <p>
                凭据{d.cloud ? "已配置" : "未配置"} · 今日已请求 {calls}{" "}
                次。失败请求也占用额度。统计仅覆盖知识服务，不含本地助手模型。
              </p>
              <label>
                每天最多请求次数，0 表示不限
                <input
                  type="number"
                  name="cap"
                  min="0"
                  max="1000000"
                  required
                  defaultValue={d.limits.cap}
                />
              </label>
              <div className="line">
                <label>
                  <input
                    type="checkbox"
                    name="off"
                    defaultChecked={!!d.limits.off}
                  />{" "}
                  暂停云端请求
                </label>
                <button className="solid">保存限额</button>
              </div>
            </form>
            <details>
              <summary>支持的模型</summary>
              {d.models.map((m: string) => (
                <p key={m}>{m}</p>
              ))}
            </details>
            {d.usage.map((r: Row) => (
              <div className="op-card" key={r.model + r.day}>
                <b>{r.model}</b>
                <p>
                  {r.day} · {r.calls} 次 · 失败 {r.failures} 次 · 服务商返回{" "}
                  {r.tokens} Tokens
                </p>
              </div>
            ))}
          </>
        )}
        {tab === "任务与备份" && (
          <>
            <h3>共享空间失败任务 · {d.jobs.length}</h3>
            {d.jobs.map((j: Row) => (
              <div className="op-card line" key={j.library + j.kind}>
                <span>
                  {j.owner} · {j.kind} · {j.attempt} 次 · {j.updated}
                </span>
                <button
                  onClick={() => send("retry/" + j.library + "/" + j.kind, {})}
                >
                  重试
                </button>
              </div>
            ))}
            <section className="op-card">
              <div className="line">
                <h3>平台数据库</h3>
                <button className="solid" onClick={() => send("backup", {})}>
                  创建并校验备份
                </button>
              </div>
              <p>
                备份存放在服务器本地，包含账号与业务数据，不含外部文件、模型凭据和
                Git 仓库。恢复请使用离线工具。
              </p>
              {d.backups.map((n: string) => (
                <p key={n}>{n}</p>
              ))}
            </section>
          </>
        )}
      </fieldset>
    </div>
  );
}
