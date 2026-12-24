import { useState, useEffect } from "react";
import { api, type Row } from "./deskApi";
import { types } from "./Capabilities";

export function useDiscovery(enabled: boolean, params: Row) {
  const key = JSON.stringify(params);
  const [result, set] = useState<Row>();
  useEffect(() => {
    if (!enabled) {
      set(undefined);
      return;
    }
    let live = true,
      retries = 0;
    async function fetchResults() {
      try {
        const response = await api("/resources/search", JSON.parse(key));
        if (!live) return;
        set({ ...response, key });
        if (
          (response.mode === "warming" || response.mode === "changed") &&
          retries++ < 12
        )
          timer = setTimeout(fetchResults, 1800);
      } catch (e: any) {
        if (live) set({ key, error: e.message });
      }
    }
    let timer = setTimeout(fetchResults, params.query ? 260 : 0);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [key, enabled]);
  return enabled && result?.key === key ? result : undefined;
}

export const modeLabel: Row = {
  warming: "模型加载中，先显示关键词结果",
  hybrid: "语义与关键词",
  off: "关键词检索",
  unavailable: "向量服务不可用，已使用关键词",
  keyword: "关键词检索",
  changed: "资源已变化，正在刷新",
  context: "按项目上下文推荐",
};
const actions: Row = {
  apply: "申请引用",
  open: "打开知识库",
  review: "查看能力",
  enabled: "已启用",
};
export function Discovery({
  project,
  query = "",
}: {
  project: string;
  query?: string;
}) {
  const r = useDiscovery(true, {
    project,
    query,
    limit: query ? 6 : 3,
    intent: query ? "search" : "recommend",
  });
  if (!r) return query ? <small>正在查找资源…</small> : null;
  if (r.error) return <small role="alert">资源检索暂不可用 · {r.error}</small>;
  if (!r.hits.length && !query) return null;
  return (
    <section className="discovery">
      <div className="line">
        <b>{query ? "知识库与能力" : "当前环境推荐"}</b>
        <small>{modeLabel[r.mode]}</small>
      </div>
      {r.hits.map((i: Row) => (
        <a key={i.id} href={"#" + i.route}>
          <div>
            <b>{i.title}</b>
            <small>
              {types[i.kind]} · {i.owner}　{i.reasons.join(" · ")}
            </small>
          </div>
          <span>{actions[i.action]} →</span>
        </a>
      ))}
      {!r.hits.length && <small>未找到匹配资源</small>}
    </section>
  );
}
