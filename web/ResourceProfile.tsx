import { environmentChoice, previewChoice } from "./environmentChoice";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  BookOpen,
  Boxes,
  Settings2,
  ShieldCheck,
} from "lucide-react";
import { api, type Row } from "./deskApi";
import "./resourceProfile.css";

export const kinds: Record<string, string> = {
  knowledge: "知识库",
  skill: "Skill",
  prompt: "Prompt",
  agent: "Agent",
  tool: "工具",
};
export const scopes: Record<string, string> = {
  personal: "仅自己",
  space: "空间可用",
  market: "市场上架",
  legacy: "历史发布",
  builtin: "平台内置",
};
const origins: Record<string, string> = {
  user: "继承个人默认",
  scoped: "原有环境范围",
  environment: "本环境固定",
  off: "本环境已关闭",
  none: "未启用",
};

type Props = {
  data: Row;
  state: Row;
  initialEnvironment?: string;
  onChange?: () => void;
  open?: (environment: string) => void;
};

function Environment({
  data,
  environment,
  onChange,
}: {
  data: Row;
  environment: Row;
  onChange?: () => void;
}) {
  const url =
    "/environments/" + encodeURIComponent(environment.id) + "/resources";
  const [snapshot, set] = useState<Row>();
  const [error, fail] = useState("");
  const [retry, reload] = useState(0);
  const [confirm, preview] = useState<Row>();
  const [busy, wait] = useState(false);
  const [saved, done] = useState(false);
  useEffect(() => {
    let live = true;
    api(url + "?inspect_resource=" + encodeURIComponent(data.resource_id))
      .then((result) => {
        if (live) set(result);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [url, retry, data.resource_id]);
  if (error)
    return (
      <div role="alert">
        {error}
        <button
          onClick={() => {
            fail("");
            set(undefined);
            reload((n) => n + 1);
          }}
        >
          重新核对配置
        </button>
      </div>
    );
  if (!snapshot) return <p role="status">正在核对环境配置…</p>;
  if (data.resource_type === "knowledge") {
    const included = snapshot.knowledge.some(
      (b: Row) => b.resource_id === data.resource_id,
    );
    return (
      <strong>
        {included
          ? "已纳入环境检索"
          : environment.tools?.search === false
            ? "环境检索已关闭"
            : "未纳入环境检索"}
      </strong>
    );
  }
  const item = snapshot.resources.find(
    (r: Row) => r.resource_id === data.resource_id,
  );
  if (!item) return <span>此资源不在环境可配置列表中。</span>;
  const deps: Row[] = item.pin_preview?.dependencies || [];
  const affected: string[] = confirm?.impact
    ? confirm.impact.agents
        .filter(
          (a: Row) =>
            a.before?.status === "ready" && a.after?.status === "unavailable",
        )
        .map((a: Row) => a.before.name)
    : item.pin_preview?.affected || [];
  const blocked = deps.some((d) =>
    ["conflict", "unavailable"].includes(d.status),
  );
  const unavailable = item.status === "unavailable";
  const mismatch = item.offered !== data.number;
  const current = item.version
    ? "v" + item.version + " · " + origins[item.origin]
    : origins[item.origin];
  async function inspect() {
    wait(true);
    try {
      const choice = environmentChoice(item, "pin", item.offered);
      const next = snapshot?.change_preview
        ? await previewChoice(url, choice)
        : choice;
      if ("impact" in next) {
        const before = (next.impact as Row).before;
        if (
          (before?.version ?? null) !== item.version ||
          (before &&
            (before.status !== item.status || before.origin !== item.origin))
        ) {
          throw new Error("环境配置已变化，请重新核对后再固定版本");
        }
      }
      preview(next);
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  async function apply() {
    if (!confirm) return;
    wait(true);
    try {
      await api(url, confirm);
      onChange?.();
      set(undefined);
      done(true);
      reload((n) => n + 1);
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
      preview(undefined);
    }
  }
  return (
    <>
      <div className="rp-row">
        <strong>
          {unavailable ? "不可用 · " : ""}
          {current}
        </strong>
        {item.pin_preview &&
          !blocked &&
          !mismatch &&
          item.override !== item.offered &&
          !confirm && (
            <button disabled={busy} className="solid" onClick={inspect}>
              固定到此环境 · v{item.offered}
            </button>
          )}
      </div>
      {deps.length > 0 && (
        <div className="rp-deps">
          <b>v{item.offered} 依赖</b>
          {deps.map((d, i) => (
            <div key={i}>
              {d.name && (
                <span>
                  {d.name}
                  {d.version ? " v" + d.version : ""} ·{" "}
                </span>
              )}
              {
                (
                  {
                    ready: "可用",
                    scope: "未纳入检索",
                    manual: "需手动连接",
                    oversize: "超出加载上限",
                    unavailable: "依赖不可用",
                    conflict: "依赖版本与环境配置冲突",
                  } as Row
                )[d.status]
              }
            </div>
          ))}
        </div>
      )}
      {!item.pin_preview && (
        <p>服务暂不支持影响预览，请到环境配置中管理版本。</p>
      )}
      {blocked && <p role="alert">请先处理依赖问题，再固定此助手。</p>}
      {mismatch && <p role="alert">可用版本已变化，请重新打开资源详情。</p>}
      {unavailable && <p>请检查助手依赖的权限与版本配置。</p>}
      {data.resource_type === "tool" && <p>仅登记工具，连接需另外配置。</p>}
      {saved && item.override === item.offered && (
        <small role="status">环境配置已保存并重新核对。</small>
      )}
      {confirm && (
        <div className="rp-confirm">
          <b>确认更改「{environment.name}」</b>
          <p>
            {current} → 固定 v{item.offered}
            。只影响这个环境，后续不再跟随个人默认版本。
          </p>
          {affected.length > 0 && (
            <p role="alert">
              依赖版本将发生冲突，「{affected.join("、")}」将无法继续加载
            </p>
          )}
          {data.resource_type === "agent" && (
            <p>更换版本可能清除该助手在此环境的默认绑定。</p>
          )}
          <div className="rp-row">
            <button disabled={busy} onClick={() => preview(undefined)}>
              取消
            </button>
            <button disabled={busy} className="solid" onClick={apply}>
              {busy ? "保存中…" : "确认固定"}
            </button>
          </div>
        </div>
      )}
    </>
  );
}

export function ResourceProfile({
  data,
  state,
  initialEnvironment,
  onChange,
  open,
}: Props) {
  const [selected, select] = useState(initialEnvironment);
  const environment =
    state.contexts.find((x: Row) => x.id === selected) ||
    state.contexts.find((x: Row) => x.active);
  const book = data.resource_type === "knowledge";
  const locked = data.action === "apply";
  const configurable =
    state.environment_choices &&
    environment &&
    !locked &&
    (book || data.source === "team");
  const library = book
    ? state.books.find((b: Row) => b.resource_id === data.resource_id)
    : undefined;
  const access =
    library?.role === "lead"
      ? "可管理"
      : library?.options?.members_upload &&
          ["member", "contribute"].includes(library.role)
        ? "可投稿"
        : "可阅读";
  const rights = locked
    ? "仅公开介绍"
    : book
      ? access
      : data.source === "builtin"
        ? "可查看模板"
        : data.source === "legacy"
          ? "可查看发布记录"
          : "可查看版本";
  const action = locked
    ? "申请引用"
    : book
      ? open
        ? "使用知识库"
        : "打开知识库"
      : data.source === "builtin"
        ? "查看模板"
        : data.source === "legacy"
          ? "进入技能空间"
          : open
            ? "查看市场能力"
            : "打开能力";
  return (
    <article className="rp">
      <div className="rp-row">
        <div className="rp-title">
          {book ? <BookOpen /> : <Boxes />}
          <div>
            <small>
              {kinds[data.resource_type]} · {scopes[data.scope]}
            </small>
            <h2>{data.title}</h2>
          </div>
        </div>
        {open ? (
          <button className="solid" onClick={() => open(environment?.id)}>
            {action}
            <ArrowUpRight />
          </button>
        ) : (
          <a className="solid" href={data.href}>
            {action}
            <ArrowUpRight />
          </a>
        )}
      </div>
      {data.description && <p>{data.description}</p>}
      <dl>
        <div>
          <dt>所属空间或来源</dt>
          <dd>{data.owner}</dd>
        </div>
        <div>
          <dt>我的权限</dt>
          <dd>{rights}</dd>
        </div>
        <div>
          <dt>{book ? "更新方式" : "可见版本"}</dt>
          <dd>
            {book ? (locked ? "公开介绍" : "在线更新") : "v" + data.number}
          </dd>
        </div>
        <div>
          <dt>{book ? "介绍修订" : "市场上架"}</dt>
          <dd>
            {book
              ? data.listing_revision
                ? "r" + data.listing_revision
                : "未上架"
              : data.market_number
                ? "v" + data.market_number
                : data.source === "team"
                  ? "未上架"
                  : "不适用"}
          </dd>
        </div>
      </dl>
      {locked && (
        <p className="rp-note">
          <ShieldCheck />
          获得授权后才能阅读正文、加入工作环境。
        </p>
      )}
      {data.market_number && data.market_number !== data.number && (
        <p className="rp-note">
          市场展示 v{data.market_number}。你的空间可用版本为 v{data.number}。
        </p>
      )}
      {configurable && (
        <div className="rp-environment">
          <div className="rp-row">
            <h3>
              <Settings2 />
              生效范围
            </h3>
            <select
              aria-label="查看工作环境"
              value={environment.id}
              onChange={(e) => select(e.target.value)}
            >
              {state.contexts.map((x: Row) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                  {x.active ? " · 网页默认" : ""}
                </option>
              ))}
            </select>
          </div>
          <Environment
            key={environment.id + ":" + data.resource_id}
            {...{ data, environment, onChange }}
          />
          <a href={"#environments/" + environment.id}>
            管理环境配置 <ArrowUpRight />
          </a>
        </div>
      )}
      {data.template_release && (
        <p>
          派生模板　
          <a href={"#resources/" + data.template_release.split("@")[0]}>
            {data.template_release}
          </a>
        </p>
      )}
      {data.releases.length > 0 && (
        <details className="rp-history">
          <summary>可见版本记录 · {data.releases.length}</summary>
          {data.releases.map((v: Row) => (
            <div key={v.release_id} className="rp-row">
              <b>
                v{v.number}
                {v.number === data.market_number ? " · 市场上架" : ""}
              </b>
              <span>{v.published_at?.slice(0, 10)}</span>
              <code>{v.release_id}</code>
            </div>
          ))}
        </details>
      )}
      <small>资源 ID　{data.resource_id}</small>
    </article>
  );
}
