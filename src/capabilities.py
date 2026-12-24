"""Declarative resources. No process launch, network calls or credential storage fields."""

import json
import re

from library import require, visible

FIELDS = {
    "prompt": {"template"},
    "mcp": {"transport", "tools", "permissions", "env"},
    "agent": {"role", "instructions", "references"},
}
PHASES = {"概念", "计划", "开发", "验证", "发布", "生命周期"}


def references(c, user, ids):
    books = {b["id"]: b for b in visible(c, user) if b["kind"] == "shared"}
    result = []
    for key in ids:
        if key in books:
            result.append(dict(id=key, kind="knowledge", name=books[key]["name"]))
            continue
        row = c.execute(
            """SELECT r.name,r.kind FROM policy_releases r
            LEFT JOIN kb_members m ON m.team=r.team AND m.username=?
            WHERE r.id=? AND r.kind!='agent' AND r.version=CASE WHEN m.role IS NULL THEN r.listed ELSE r.current END""",
            (user,key),
        ).fetchone()
        result.append(
            dict(id=key, name=row[0], kind=row[1] or "skill")
            if row
            else dict(id=key, unavailable=True)
        )
    return result


def validate(c, user, kind, text, files):
    require(not files, "配置资源不支持附件", 422)

    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "配置字段不能重复", 422)
        return obj

    try:
        data = json.loads(text, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        require(False, "请填写有效配置", 422)
    if kind=="agent" and isinstance(data,dict):
        runtime=data.pop("runtime","harness")
        require(runtime in ("wiki","harness"),"未知运行方式",422)
        if runtime=="wiki":
            require(data.get("references")==[],"Wiki 助手只使用本库授权材料",422)
    require(
        isinstance(data, dict)
        and set(data) == FIELDS[kind] | {"name", "description", "tags", "phases"},
        "配置字段不完整或包含额外字段",
        422,
    )

    def field(key, limit):
        value = data[key]
        require(
            isinstance(value, str)
            and value.strip()
            and len(value) <= limit
            and "\x00" not in value,
            f"请填写 {key}，最多 {limit} 字符",
            422,
        )
        return value.strip()

    def strings(key, pattern, minimum=0):
        values = data[key]
        require(
            isinstance(values, list)
            and minimum <= len(values) <= 32
            and all(isinstance(v, str) and re.fullmatch(pattern, v) for v in values)
            and len(set(values)) == len(values),
            f"请检查 {key}，最多 32 项，不可重复",
            422,
        )
        return values

    name = field("name", 64)
    description = field("description", 1024)
    strings("tags", r"[\w.+#/-]{1,32}")
    require(set(strings("phases", r"\w+")) <= PHASES, "无效的 IPD 阶段", 422)
    if kind == "mcp":
        require(
            data["transport"] in ("stdio", "streamable-http", "sse"),
            "请选择连接方式",
            422,
        )
        strings("tools", r"[\w.-]{1,96}", 1)
        strings("env", r"[A-Z_][A-Z0-9_]{0,63}")
        field("permissions", 500)
    elif kind == "prompt":
        template = field("template", 12000)
        rest = re.sub(r"\{\{[a-zA-Z_][a-zA-Z0-9_]{0,63}\}\}", "", template)
        require("{{" not in rest and "}}" not in rest, "变量请使用 {{name}} 格式", 422)
    else:
        field("role", 128)
        field("instructions", 8000)
        ids = strings("references", r"[\w-]{1,128}")
        require(
            all(not r.get("unavailable") for r in references(c, user, ids)),
            "部分关联资源已失效或无权访问，请移除后重试",
            403,
        )
    require(
        not re.search(
            r"(?i)(?:sk-[\w-]{12,}|bearer\s+\S{8,}|(?:api[_-]?key|token|password|secret)\s*[:=]\s*\S+|-----BEGIN [\w ]*PRIVATE KEY)",
            " ".join(v for v in data.values() if isinstance(v, str))
            + " "
            + " ".join(x for v in data.values() if isinstance(v, list) for x in v),
        ),
        "疑似包含凭据，请仅登记环境变量名",
        422,
    )
    return name, description
