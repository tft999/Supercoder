import { useMemo, useState, useRef } from "react";
import {
  forceSimulation,
  forceManyBody,
  forceX,
  forceY,
  forceLink,
  forceCollide,
} from "d3-force";
import { Plus, Minus, Scan, Search } from "lucide-react";
import { catalog, wikiLinks, type Page } from "./WikiText";

type Dot = {
  id: string;
  title: string;
  x: number;
  y: number;
  count: number;
  r: number;
  color: string;
};
type Line = { source: Dot; target: Dot; kind: string };
const colors: Record<string, string> = {
  concept: "#2673d9",
  entity: "#159989",
  comparison: "#d98126",
  index: "#b4559a",
  procedure: "#168673",
  synthesis: "#7662cc",
};
const clean = (s: string) =>
  s.replace(/^Experience · /, "").replace(/ · \d+$/, "");
const types: Record<string, string> = {
  supports: "支持",
  extends: "扩展",
  criticizes: "反例",
  related: "相关",
};
function network(pages: Page[], similar: boolean) {
  const resolve = catalog(pages);
  const nodes = new Map(
    pages.map((p) => [
      p.id,
      {
        id: p.id,
        title: p.title,
        x: NaN,
        y: NaN,
        count: 0,
        r: 6,
        color: colors[p.wiki_type || ""] || "#58749b",
      },
    ]),
  );
  const edges = new Map<string, Line>();
  function connect(a: string, b: string | null | undefined, kind: string) {
    if (!b || a === b || !nodes.has(b)) return;
    const key = [a, b].sort().join(":");
    if (!edges.has(key))
      edges.set(key, { source: nodes.get(a)!, target: nodes.get(b)!, kind });
  }
  for (const p of pages)
    for (const [kind, targets] of Object.entries(p.edges || {})) {
      if (types[kind])
        for (const t of targets) connect(p.id, resolve(t), types[kind]);
    }
  for (const p of pages) {
    wikiLinks(p.body, resolve, (id) => connect(p.id, id, "双链"));
  }
  // Rare shared identifiers and Chinese bigrams suggest neighbors without writing edges.
  if (similar) {
    const index = new Map<string, string[]>();
    const scores = new Map<string, Map<string, number>>();
    for (const p of pages) {
      const terms = new Set<string>();
      for (const [w] of (clean(p.title) + " " + p.body.slice(0, 1300))
        .toLowerCase()
        .matchAll(/[a-z_][a-z_0-9]{3,}|\p{Script=Han}{2,}/gu)) {
        if (/^[a-z_]/.test(w)) terms.add(w);
        else
          for (let i = 1; i < w.length; i++) terms.add(w.slice(i - 1, i + 1));
      }
      scores.set(p.id, new Map());
      for (const w of terms) {
        if (!index.has(w)) index.set(w, []);
        index.get(w)!.push(p.id);
      }
    }
    for (const ids of index.values()) {
      if (ids.length > Math.max(2, Math.min(25, pages.length * 0.24))) continue;
      for (const id of ids)
        for (const peer of ids)
          if (peer !== id) {
            const row = scores.get(id)!;
            row.set(peer, (row.get(peer) || 0) + 2 / ids.length);
          }
    }
    for (const [id, row] of scores)
      for (const [peer, score] of [...row]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 2)) {
        if (score >= 1.5) connect(id, peer, "相似");
      }
  }
  return { nodes: [...nodes.values()], edges: [...edges.values()] };
}
function layout(net: ReturnType<typeof network>, focus: string) {
  const edges = net.edges.filter(
    (e) => !focus || [e.source.id, e.target.id].includes(focus),
  );
  const ids = new Set(edges.flatMap((e) => [e.source.id, e.target.id]));
  const nodes = net.nodes
    .filter((n) => !focus || ids.has(n.id) || n.id === focus)
    .map((n) => ({ ...n }));
  const lookup = new Map(nodes.map((n) => [n.id, n]));
  const links = edges.map((e) => ({
    ...e,
    source: lookup.get(e.source.id)!,
    target: lookup.get(e.target.id)!,
  }));
  for (const e of links) {
    e.source.count++;
    e.target.count++;
  }
  for (const n of nodes) n.r = 6 + Math.min(8, n.count * 1.2);
  forceSimulation(nodes)
    .force(
      "links",
      forceLink(links)
        .distance(87)
        .strength((e) => ((e as Line).kind === "相似" ? 0.28 : 0.64)),
    )
    .force("charge", forceManyBody().strength(-290))
    .force("x", forceX().strength(0.046))
    .force("y", forceY().strength(0.09))
    .force("collision", forceCollide(33))
    .stop()
    .tick(nodes.length > 300 ? 65 : 155);
  const w = Math.max(215, ...nodes.map((n) => Math.abs(n.x) + 68));
  const h = Math.max(160, ...nodes.map((n) => Math.abs(n.y) + 50));
  return { nodes: nodes.sort((a, b) => b.count - a.count), links, w, h };
}

export default function WikiGraph({
  pages,
  current,
  onOpen,
}: {
  pages: Page[];
  current?: string;
  onOpen: (id: string) => void;
}) {
  const [local, setLocal] = useState(true),
    [similar, setSimilar] = useState(true),
    [hover, H] = useState(""),
    [q, Q] = useState("");
  const [view, V] = useState({ x: 0, y: 0, k: 1 });
  const drag = useRef<{ x: number; y: number; dx: number; dy: number } | null>(
    null,
  );
  const net = useMemo(() => network(pages, similar), [pages, similar]);
  const focus = (local && current) || "";
  const { nodes, links, w, h } = useMemo(
    () => layout(net, focus),
    [net, focus],
  );
  const active = hover || current;
  const near = links.filter(
    (e) => e.source.id === active || e.target.id === active,
  );
  const neighbors = new Set(near.flatMap((e) => [e.source.id, e.target.id]));
  const match = (n: Dot) =>
    n.title.toLowerCase().includes(q.trim().toLowerCase());
  const hits = net.nodes.filter(match);
  const count = links.filter((e) => e.kind !== "相似").length;
  const reset = () => V({ x: 0, y: 0, k: 1 });
  const zoom = (factor: number) =>
    V((v) => ({ ...v, k: Math.min(6, Math.max(0.4, v.k * factor)) }));
  const labels: Dot[] = [];
  const size = Math.max(10, Math.min(18, w / 29)) / Math.sqrt(view.k);
  const show = (n: Dot) => {
    if (n.id === active) return true;
    if (
      (q && !match(n)) ||
      (hover && !neighbors.has(n.id)) ||
      labels.some(
        (a) =>
          Math.abs(a.x - n.x) < size * 9 && Math.abs(a.y - n.y) < size * 1.9,
      )
    )
      return false;
    labels.push(n);
    return true;
  };
  return (
    <section className="wikiMap">
      <div className="mapTop">
        <h2>知识图谱</h2>
        <button
          className={!focus ? "active" : ""}
          onClick={() => {
            setLocal(false);
            reset();
          }}
        >
          全库
        </button>
        <button
          disabled={!current}
          className={focus ? "active" : ""}
          onClick={() => {
            setLocal(true);
            reset();
          }}
        >
          当前页
        </button>
      </div>
      <div className="mapTop">
        <label>
          <Search />
          <input
            placeholder="定位页面"
            value={q}
            onChange={(e) => Q(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && hits.length) {
                Q("");
                reset();
                onOpen(hits[0].id);
              }
            }}
          />
        </label>
        <button title="缩小" onClick={() => zoom(0.8)}>
          <Minus />
        </button>
        <button title="放大" onClick={() => zoom(1.25)}>
          <Plus />
        </button>
        <button title="适应画布" onClick={reset}>
          <Scan />
        </button>
      </div>
      {q && (
        <div className="mapHits">
          {hits.length
            ? hits.slice(0, 5).map((n) => (
                <button
                  key={n.id}
                  onClick={() => {
                    Q("");
                    onOpen(n.id);
                    reset();
                  }}
                >
                  {n.title}
                </button>
              ))
            : "没有匹配的页面"}
        </div>
      )}
      <svg
        className="constellation"
        viewBox={[
          -w / view.k - view.x,
          -h / view.k - view.y,
          (2 * w) / view.k,
          (2 * h) / view.k,
        ].join(" ")}
        onPointerDown={(e) => {
          if (e.target !== e.currentTarget) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          drag.current = { x: e.clientX, y: e.clientY, dx: view.x, dy: view.y };
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d) return;
          const scale = e.currentTarget.getScreenCTM()!.a;
          V({
            ...view,
            x: d.dx + (e.clientX - d.x) / scale,
            y: d.dy + (e.clientY - d.y) / scale,
          });
        }}
        onLostPointerCapture={() => (drag.current = null)}
      >
        {links.map((e, i) => (
          <line
            key={i}
            x1={e.source.x}
            y1={e.source.y}
            x2={e.target.x}
            y2={e.target.y}
            stroke={
              near.includes(e)
                ? "#3476df"
                : e.kind === "相似"
                  ? "#95aac8"
                  : "#627da9"
            }
            strokeDasharray={e.kind === "相似" ? "5 4" : undefined}
            strokeWidth={near.includes(e) ? 2 : 1.2}
            opacity={hover && !near.includes(e) ? 0.16 : 0.85}
            vectorEffect="non-scaling-stroke"
            pointerEvents="none"
          />
        ))}
        {nodes.map((n) => (
          <g
            key={n.id}
            transform={"translate(" + n.x + " " + n.y + ")"}
            opacity={
              (q && !match(n)) ||
              (hover && n.id !== hover && !neighbors.has(n.id))
                ? 0.19
                : 1
            }
            onMouseEnter={() => H(n.id)}
            onMouseLeave={() => H("")}
            onClick={() => {
              H("");
              onOpen(n.id);
              if (local) reset();
            }}
            style={{ cursor: "pointer" }}
          >
            <title>{n.title}</title>
            <circle
              r={n.r + 7}
              fill={
                n.id === active || (q && match(n)) ? "#bfd9ff" : "transparent"
              }
            />
            <circle
              r={n.r}
              fill={n.id === current ? "#135be2" : n.color}
              stroke="white"
              strokeWidth="1.4"
            />
            {show(n) && (
              <text
                textAnchor="middle"
                y={n.r + size + 4}
                fontSize={size}
                fontWeight={n.id === active ? 700 : 500}
                fill="#304366"
                stroke="#f8faff"
                strokeWidth="4"
                paintOrder="stroke"
              >
                {clean(n.title).slice(0, 11)}
                {clean(n.title).length > 11 ? "…" : ""}
              </text>
            )}
          </g>
        ))}
      </svg>
      <div className="mapTop legend">
        <span>{nodes.length} 页</span>
        <span>━ 明确关联 {count}</span>
        <label>
          <input
            type="checkbox"
            checked={similar}
            onChange={() => {
              setSimilar(!similar);
              reset();
            }}
          />
          ┄ 相似推荐 {links.length - count}
        </label>
      </div>
      <small>
        {nodes.find((n) => n.id === active)?.title ||
          "点击节点阅读 · 拖动画布平移"}{" "}
      </small>
      {current &&
        links
          .filter((e) => e.source.id === current || e.target.id === current)
          .map((e, i) => {
            const out = e.source.id === current,
              peer = out ? e.target : e.source;
            return (
              <button
                key={i}
                className="row"
                onClick={() => {
                  onOpen(peer.id);
                  reset();
                }}
              >
                <em>
                  {e.kind === "相似" ? "相似" : (out ? "→ " : "← ") + e.kind}
                </em>
                {clean(peer.title)}
              </button>
            );
          })}
    </section>
  );
}
