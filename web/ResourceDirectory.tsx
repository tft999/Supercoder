import { useEffect, useState } from "react";
import { ArrowRight, Search } from "lucide-react";
import { api, type Row } from "./deskApi";
import "./resourceDirectory.css";

import { ResourceProfile, kinds, scopes } from "./ResourceProfile";
const sources: Record<string, string> = {
  knowledge: "知识库",
  team: "团队能力",
  legacy: "历史 Skill",
  builtin: "平台内置",
};
const pageSize = 30;

function Version({ r }: { r: Row }) {
  return r.resource_type === "knowledge" ? (
    <span>
      {r.action === "apply" ? "仅公开介绍" : "在线更新"}
      {r.listing_revision ? " · 介绍修订 " + r.listing_revision : ""}
    </span>
  ) : (
    <span>
      v{r.number}
      {r.market_number && r.market_number !== r.number
        ? " · 市场 v" + r.market_number
        : ""}
    </span>
  );
}

function Origin({ r }: { r: Row }) {
  return (
    <a href={r.href}>
      {r.action === "apply"
        ? "申请引用"
        : r.action === "template"
          ? "查看模板"
          : r.source === "legacy"
            ? "进入技能空间"
            : r.resource_type === "knowledge"
              ? "打开知识库"
              : "打开资源"}{" "}
      <ArrowRight size={15} />
    </a>
  );
}

export function ResourceDirectory({
  id,
  state,
  memory,
}: {
  id?: string;
  state: Row;
  memory: Map<string, Row>;
}) {
  const key = state.user + "/directory";
  const desktop = matchMedia("(min-width: 761px)").matches;
  const initial = desktop ? memory.get(key) : undefined;
  const [q, search] = useState<string>(initial?.q || ""),
    [kind, choose] = useState<string>(initial?.kind || ""),
    [source, filter] = useState<string>(initial?.source || ""),
    [offset, page] = useState<number>(initial?.offset || 0);
  useEffect(() => {
    if (!id && desktop) memory.set(key, { q, kind, source, offset });
  }, [id, key, q, kind, source, offset, memory, desktop]);
  const [data, set] = useState<Row>(),
    [error, fail] = useState("");
  const url = id
    ? "/resources/" + encodeURIComponent(id)
    : "/resources?" +
      new URLSearchParams({
        q,
        kind,
        source,
        offset: String(offset),
        limit: String(pageSize),
      });
  useEffect(() => {
    let live = true;
    set(undefined);
    fail("");
    const timer = setTimeout(
      () =>
        api(url)
          .then((r) => {
            if (live) set(r);
          })
          .catch((e) => {
            if (live) fail(e.message);
          }),
      id ? 0 : 150,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [url, id]);
  return (
    <div className="rm rd-directory">
      <div className="line">
        <h1>{id ? "资源详情" : "资源目录"}</h1>
        <a href={id ? "#resources" : "#market"}>
          {id ? "返回资源目录" : "浏览资源市场"} →
        </a>
      </div>
      {!id && (
        <>
          <p>
            按当前账号的权限展示资源。标有“仅公开介绍”的知识库需要先申请访问。
          </p>
          <div className="rd-filters">
            <label>
              <Search size={17} />
              <input
                type="search"
                aria-label="搜索资源目录"
                placeholder="搜索名称、来源空间或资源 ID"
                maxLength={300}
                value={q}
                onChange={(e) => {
                  search(e.target.value);
                  page(0);
                }}
              />
            </label>
            <select
              aria-label="资源类型"
              value={kind}
              onChange={(e) => {
                choose(e.target.value);
                page(0);
              }}
            >
              <option value="">全部类型</option>
              {Object.entries(kinds).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select
              aria-label="资源来源"
              value={source}
              onChange={(e) => {
                filter(e.target.value);
                page(0);
              }}
            >
              <option value="">全部来源</option>
              {Object.entries(sources).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
        </>
      )}
      {error ? (
        <p role="alert">{error}</p>
      ) : !data ? (
        <p role="status">正在读取资源…</p>
      ) : id && desktop ? (
        <ResourceProfile data={data} state={state} />
      ) : id ? (
        <section className="panel">
          <small>
            {kinds[data.resource_type]} · {scopes[data.scope]}
          </small>
          <div className="line">
            <h2>{data.title}</h2>
            <Origin r={data} />
          </div>
          <p>{data.description}</p>
          <p>
            来源　{data.owner}　·　
            <Version r={data} />
          </p>
          {data.template_release && (
            <p>
              派生模板　
              <a href={"#resources/" + data.template_release.split("@")[0]}>
                {data.template_release}
              </a>
            </p>
          )}
          <small>资源 ID　{data.resource_id}</small>
          {data.releases.length > 0 && (
            <>
              <h3>可见版本</h3>
              {data.releases.map((v: Row) => (
                <div className="rd-release" key={v.release_id}>
                  <b>v{v.number}</b>
                  <span>
                    {v.published_at}{" "}
                    {v.number === data.market_number ? " · 市场上架" : ""}
                  </span>
                  <code>{v.release_id}</code>
                </div>
              ))}
            </>
          )}
        </section>
      ) : (
        <>
          <div className="line">
            <strong>共 {data.total} 项</strong>
            {(offset > 0 || data.total > pageSize) && (
              <div className="inline">
                <button
                  disabled={!offset}
                  onClick={() => page(offset - pageSize)}
                >
                  上一页
                </button>
                {1 + offset / pageSize} / {Math.ceil(data.total / pageSize)}
                <button
                  disabled={offset + pageSize >= data.total}
                  onClick={() => page(offset + pageSize)}
                >
                  下一页
                </button>
              </div>
            )}
          </div>
          {!data.items.length && (
            <p>没有匹配的资源，请调整关键词或筛选条件。</p>
          )}
          {data.items.map((r: Row) => (
            <article className="rd-entry" key={r.resource_id}>
              <div>
                <small>
                  {kinds[r.resource_type]} · {scopes[r.scope]}
                </small>
                <h3>
                  <a href={"#resources/" + r.resource_id}>{r.title}</a>
                </h3>
                {r.description && <p>{r.description}</p>}
              </div>
              <div>
                {r.owner}
                <small>
                  <Version r={r} />
                </small>
              </div>
              <Origin r={r} />
            </article>
          ))}
        </>
      )}
    </div>
  );
}
