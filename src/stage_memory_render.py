"""Render a stage's procedural-memory view as chat Markdown or a standalone HTML page.

Pure functions: the caller passes the model built by
`project_knowledge.stage_memory_view_model`. No DB, no network.
"""
from __future__ import annotations

import html
import re
from typing import Any

STATUS_ZH = {
    "needs_agent": "等待 Agent 整理",
    "needs_confirmation": "待你确认",
    "dry_run": "草稿预览",
    "applied": "已写入团队记忆",
    "failed": "整理失败",
    "pending": "进行中",
}

KIND_ZH = {
    "procedure": "程序", "lesson": "经验教训", "method": "方法",
    "experience": "失败经验", "decision": "决策", "policy": "规范",
    "preference": "偏好", "work_requirement": "需求", "deliverable_spec": "交付规范",
}


def _esc(value: Any) -> str:
    return html.escape(str(value or ""))


def _badge(kind: str) -> str:
    return KIND_ZH.get(kind, kind or "页面")


def _clip(text: str, limit: int = 1600) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "\n\n…（已截断）"


def _md_escape_cell(text: Any) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ")


def render_markdown(model: dict[str, Any]) -> str:
    """Chat-friendly rendering: headings, badges, evidence, lint."""
    project = model.get("project") or {}
    stage = model.get("stage") or {}
    run = model.get("run") or {}
    pages = model.get("pages") or []
    evidence = model.get("evidence") or []
    lint = model.get("lint") or {}
    counts = lint.get("counts") or {}
    status = run.get("status") or ("needs_agent" if not pages else "dry_run")
    status_zh = STATUS_ZH.get(status, status)

    lines = [
        f"## 🧠 项目程序记忆 · {model.get('project', {}).get('name', '')}",
        "",
        f"- 项目：{project.get('name')}（{project.get('id')}）",
        f"- 状态：**{status_zh}**"
        + (f" · run `{run.get('id')}`" if run.get("id") else "")
        + (f" · 写入人确认：{run.get('confirmed_by')}" if run.get("confirmed_by") else ""),
        f"- 页面 {len(pages)} 个 · 证据 {len(evidence)} 条 · Lint error {counts.get('error', 0)} / warning {counts.get('warning', 0)}",
        "",
    ]

    if not pages:
        lines += ["> 这一轮还没有页面草稿：先读项目记忆包，再提交 proposal。", ""]

    for index, page in enumerate(pages, 1):
        lines.append(f"### {index}. {page.get('title')}")
        refs = page.get("source_refs") or []
        lines.append(
            f"`{_badge(page.get('kind'))}` · type={page.get('type') or '-'} · "
            f"status={page.get('status') or 'draft'} · 证据 {len(refs)} 条"
        )
        if refs:
            lines.append("证据：" + "、".join(f"`{r}`" for r in refs))
        lines.append("")
        lines.append(_clip(page.get("body")))
        lines.append("")

    if evidence:
        lines.append("#### 本项目证据（Raw）")
        lines.append("")
        lines.append("| id | 类型 | 摘要 |")
        lines.append("| --- | --- | --- |")
        for item in evidence:
            lines.append(
                "| `{id}` | {type} | {summary} |".format(
                    id=item.get("id", ""), type=item.get("source_type", ""),
                    summary=_md_escape_cell(item.get("summary") or "(无摘要)"),
                )
            )
        lines.append("")

    issues = (lint.get("issues") or [])[:6]
    if issues:
        lines.append("#### Lint")
        lines.append("")
        for issue in issues:
            lines.append(f"- `{issue.get('kind')}`（{issue.get('severity')}）：{issue.get('path') or ''}")
        lines.append("")

    gaps = model.get("open_gaps") or []
    if gaps:
        lines.append("#### 记忆缺口（open）")
        lines.append("")
        lines.append("| 类型 | 主题 | 命中次数 |")
        lines.append("| --- | --- | --- |")
        for gap in gaps[:8]:
            lines.append(f"| {_md_escape_cell(gap.get('gap_type'))} | {_md_escape_cell(gap.get('topic_key'))} | {gap.get('hits', 1)} |")
        lines.append("")

    suspects = model.get("suspect_pages") or []
    if suspects:
        lines.append("#### 疑似需要修订的页")
        lines.append("")
        for row in suspects[:6]:
            lines.append(f"- **{row.get('title')}**：失败 {row.get('failure_n', 0)} 次 / 失败率 {row.get('failure_ratio', 0):.0%}")
        lines.append("")

    if status in {"needs_confirmation", "dry_run"}:
        lines.append("> 这份草稿还没有写进团队记忆。请先看上面的页面：要补充或修改哪一处？"
                     "确认后我再用 `confirmed_by` 写入。")
    elif status == "applied":
        lines.append("> 已写入团队记忆并提交 Git；如需修改，用 `wiki_update_page` 改这一版。")
    lines.append("")
    return "\n".join(lines)


def _inline(text: str) -> str:
    escaped = _esc(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`(.+?)`", r"<code>\1</code>", escaped)
    return escaped


def _md_to_html(text: str) -> str:
    """Tiny Markdown subset for page bodies: headings, lists, bold, inline code."""
    blocks: list[str] = []
    items: list[str] = []
    ordered = False

    def flush() -> None:
        nonlocal items
        if items:
            tag = "ol" if ordered else "ul"
            blocks.append(f"<{tag}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{tag}>")
            items = []

    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            flush()
            level = min(6, 3 + len(heading.group(1)))
            blocks.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            continue
        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        numbered = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if bullet or numbered:
            want_ordered = bool(numbered)
            if items and want_ordered != ordered:
                flush()
            ordered = want_ordered
            items.append((bullet or numbered).group(1))
            continue
        flush()
        blocks.append(f"<p>{_inline(stripped)}</p>")
    flush()
    return "\n".join(blocks)


def _gaps_html(gaps: list[dict[str, Any]] | None) -> str:
    if not gaps:
        return ""
    rows = "".join(
        f"<tr><td><code>{_esc(g.get('gap_type'))}</code></td><td>{_esc(g.get('topic_key'))}</td>"
        f"<td>{_esc(g.get('hits', 1))}</td><td>{_esc((g.get('query_text') or '')[:60])}</td></tr>"
        for g in gaps[:10]
    )
    return (f"<h3>记忆缺口（open，{len(gaps)}）</h3>"
            "<table><thead><tr><th>类型</th><th>主题</th><th>命中</th><th>查询</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>")


def _suspects_html(rows: list[dict[str, Any]] | None) -> str:
    if not rows:
        return ""
    items = "".join(
        f"<li><strong>{_esc(r.get('title'))}</strong>：失败 {_esc(r.get('failure_n', 0))} 次"
        f"（失败率 {(_esc(round(float(r.get('failure_ratio', 0)) * 100, 1)))}%）"
        f"，检索 {_esc(r.get('retrieved_n', 0))} 次</li>"
        for r in rows[:8]
    )
    return f"<h3>疑似需要修订的页（{len(rows)}）</h3><ul>{items}</ul>"


def render_html(model: dict[str, Any]) -> str:
    """Standalone page: no external CSS/JS, safe to save and open."""
    project = model.get("project") or {}
    stage = model.get("stage") or {}
    run = model.get("run") or {}
    pages = model.get("pages") or []
    evidence = model.get("evidence") or []
    lint = model.get("lint") or {}
    counts = lint.get("counts") or {}
    status = run.get("status") or ("dry_run" if pages else "needs_agent")
    status_zh = STATUS_ZH.get(status, status)

    cards = []
    for index, page in enumerate(pages, 1):
        refs = page.get("source_refs") or []
        chips = "".join(f'<span class="chip">{_esc(r)}</span>' for r in refs)
        cards.append(f"""
        <article class="card">
          <header>
            <span class="num">{index}</span>
            <h2>{_esc(page.get('title'))}</h2>
            <span class="badge">{_esc(_badge(page.get('kind')))}</span>
          </header>
          <p class="meta">type={_esc(page.get('type') or '-')} · status={_esc(page.get('status') or 'draft')}
            · confidence={_esc(page.get('confidence') or 'medium')} · 证据 {len(refs)} 条</p>
          <div class="chips">{chips}</div>
          <div class="body">{_md_to_html(page.get('body'))}</div>
        </article>""")

    ev_rows = "".join(
        f"<tr><td><code>{_esc(e.get('id'))}</code></td><td>{_esc(e.get('source_type'))}</td>"
        f"<td>{_esc(e.get('summary') or '(无摘要)')}</td></tr>"
        for e in evidence
    )
    issue_rows = "".join(
        f"<li><code>{_esc(i.get('kind'))}</code>（{_esc(i.get('severity'))}）{_esc(i.get('path'))}</li>"
        for i in (lint.get("issues") or [])[:12]
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>项目程序记忆 · {_esc(stage.get('key'))}</title>
<style>
  :root {{ --ink:#14181f; --muted:#5b6472; --line:#e3e7ee; --bg:#f6f7f9; --accent:#2f6fed; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
         font:15px/1.65 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif; }}
  main {{ max-width:900px; margin:0 auto; padding:32px 20px 64px; }}
  h1 {{ font-size:24px; margin:0 0 6px; }}
  .sub {{ color:var(--muted); margin:0 0 18px; }}
  .summary {{ display:flex; flex-wrap:wrap; gap:10px; margin:0 0 22px; }}
  .pill {{ background:#fff; border:1px solid var(--line); border-radius:999px;
           padding:4px 12px; font-size:13px; color:var(--muted); }}
  .pill strong {{ color:var(--ink); }}
  .card {{ background:#fff; border:1px solid var(--line); border-radius:12px;
           padding:18px 20px; margin:0 0 16px; }}
  .card header {{ display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; }}
  .card h2 {{ font-size:17px; margin:0; }}
  .num {{ color:var(--accent); font-weight:700; }}
  .badge {{ margin-left:auto; background:#eef3ff; color:var(--accent);
            border-radius:999px; padding:2px 10px; font-size:12px; }}
  .meta {{ color:var(--muted); font-size:13px; margin:6px 0 8px; }}
  .chips {{ display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px; }}
  .chip {{ font:12px/1.4 ui-monospace,Consolas,monospace; background:#f2f4f8;
           border:1px solid var(--line); border-radius:6px; padding:1px 7px; }}
  .body {{ background:#fbfcfe; border:1px solid var(--line); border-radius:8px;
           padding:10px 14px; font-size:14px; }}
  .body p {{ margin:6px 0; }}
  .body h4, .body h5, .body h6 {{ margin:12px 0 4px; font-size:14px; color:#26303d; }}
  .body ul, .body ol {{ margin:6px 0 6px 20px; padding:0; }}
  .body code {{ font:12.5px ui-monospace,Consolas,monospace; background:#f2f4f8;
                border:1px solid var(--line); border-radius:5px; padding:0 4px; }}
  table {{ border-collapse:collapse; width:100%; background:#fff; font-size:13px; }}
  th, td {{ border:1px solid var(--line); padding:6px 8px; text-align:left; vertical-align:top; }}
  th {{ background:#f2f5fa; }}
  h3 {{ margin:26px 0 8px; font-size:16px; }}
  .note {{ background:#fff8e6; border:1px solid #f0dca4; border-radius:10px;
           padding:12px 14px; color:#6b4d00; font-size:14px; }}
  .applied {{ background:#eaf7ee; border-color:#bfe3c9; color:#1c5b32; }}
  footer {{ color:var(--muted); font-size:12px; margin-top:24px; }}
</style></head>
<body><main>
  <h1>项目程序记忆 · {_esc(stage.get('name') or stage.get('key'))}</h1>
  <p class="sub">{_esc(project.get('name'))}（{_esc(project.get('id'))}）· 项目 {_esc(project.get('name'))}
    · {_esc(status_zh)}</p>
  <div class="summary">
    <span class="pill">页面 <strong>{len(pages)}</strong></span>
    <span class="pill">证据 <strong>{len(evidence)}</strong></span>
    <span class="pill">Lint error <strong>{counts.get('error', 0)}</strong></span>
    <span class="pill">Lint warning <strong>{counts.get('warning', 0)}</strong></span>
    <span class="pill">run <strong>{_esc(run.get('id') or '-')}</strong></span>
  </div>
  {('<div class="note">草稿尚未写入团队记忆：确认/补充后再用 confirmed_by 写入。</div>'
    if status in {'needs_confirmation', 'dry_run'} else
   ('<div class="note applied">已写入团队记忆（Git 已提交）。</div>'
    if status == 'applied' else ''))}
  <h3>程序记忆页面</h3>
  {''.join(cards) if cards else '<p class="sub">还没有页面草稿。</p>'}
  <h3>本项目证据（Raw）</h3>
  <table><thead><tr><th>id</th><th>类型</th><th>摘要</th></tr></thead><tbody>{ev_rows}</tbody></table>
  {f'<h3>Lint</h3><ul>{issue_rows}</ul>' if issue_rows else ''}
  {_gaps_html(model.get('open_gaps'))}
  {_suspects_html(model.get('suspect_pages'))}
  <footer>由 SuperCoder 项目知识区生成 · 参考 WASP-Mem（arXiv:2611.04003）：
    Agent 组织程序记忆，人负责诊断。</footer>
</main></body></html>"""
