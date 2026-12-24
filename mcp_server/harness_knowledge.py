"""Local DSH bridge. Only the host supplies the workspace and identity file."""

import json
import os
from pathlib import Path
import re
import sys
import subprocess
import hashlib
from urllib.parse import urlsplit
import requests
from device_store import load_device
from desk_workspace import identify, resolve


def topics(text):
    # Compare locally. Never forward a user message to /search.
    terms = set(re.findall(r"[a-zA-Z][a-zA-Z0-9]{2,}", text.lower()))
    for part in re.findall(r"[\u4e00-\u9fff]+", text):
        terms.update(part[i : i + 2] for i in range(len(part) - 1))
    return terms - set(
        "请帮 帮我 实现 增加 修改 调整 项目 团队 规范 知识 识库 业务 规则 经验 文档 根据 按照 要求 相关 逻辑 需要 处理 如何 功能 代码 测试 接口 工作 确认 使用 关于 问题 wiki the for and this".split()
    )


def choose(records, text):
    """Load explicit picks and high-confidence matches. Let the model choose the rest."""
    groups = {}
    for r in records:
        groups.setdefault(r["name"], []).append(r)
    # Shell snippets often include $PWD, $env:PATH, $HOME and $testTmp.
    # They must not suppress the catalogue or count as excluded skills.
    names = []

    def mention(match):
        name, quoted, plain = match.groups()
        owner = quoted or plain or ""
        if name.lower() not in groups and not owner and "-" not in name:
            if name != name.lower() or match.start() != 0:
                return match.group()
        names.append((name.lower(), owner.lower()))
        return " Skill "

    intent = re.sub(
        r'\$([a-zA-Z][a-zA-Z0-9-]*)(?![a-zA-Z0-9_:\\/\-])(?:@(?:"([^"]+)"|([^\s，。；,、！？!?）]+)))?',
        mention,
        text,
    )
    skipped = bool(
        re.search(
            r"(不要|不需要|别|无需|不用|跳过|禁止|do not|don't|skip).{0,18}(审查|评审|review|skill)|只(做|需)?格式化|仅格式化",
            intent,
            re.I,
        )
    )
    if skipped:
        return [], [], ["本轮按要求跳过 Skill"]
    picked = []
    catalog = []
    warnings = []
    for name, options in groups.items():
        explicit = [team for n, team in names if n == name]
        if names and not explicit:
            continue
        if explicit and explicit[0]:
            options = [
                i
                for i in options
                if i["owner"].lower() == explicit[0] or i["id"].lower() == explicit[0]
            ]
        if len(options) != 1:
            choices = []
            for i in groups[name]:
                owner = i["owner"]
                if (
                    '"' in owner
                    or sum(s["owner"].lower() == owner.lower() for s in groups[name])
                    > 1
                ):
                    choices.append(f"{owner}（${name}@{i['id']}）")
                else:
                    choices.append(f'${name}@"{owner}"')
            warnings.append("请指定团队：" + "、".join(choices))
            continue
        r = options[0]
        direct = (
            "代码审查" in r["description"] or "code review" in r["description"].lower()
        ) and re.search(
            r"代码审查|审查.{0,8}(代码|改动|变更)|(?:review|评审).{0,12}(改动|变更|代码|pr)|pr.{0,15}(风险|回归|问题|review)",
            text,
            re.I,
        )
        if explicit or direct:
            picked.append(r)
        else:
            catalog.append(
                dict(
                    id=r["id"],
                    name=name,
                    owner=r["owner"],
                    version=r["version"],
                    description=r["description"][:240],
                )
            )
    if any(n not in groups for n, _ in names):
        warnings.append("指定的 Skill 未启用或不在本项目范围")
    if len(picked) > 2:
        warnings.append("每轮最多加载两个 Skill，请拆分任务")
    return picked[:2], catalog, warnings


# Send only recognised topic names for automatic recommendations.
_DISCOVERY_TOPICS = (
    "代码风格 编码规范 命名约定 缩进 代码审查 代码评审 合并请求 风险评估 测试覆盖 "
    "车速 车载 信号解析 缩放系数 边界检查 边界测试 边界值 信号 量程 用例 验证 "
    "幂等 退款 重试 支付 接口规范 接口设计 回滚 发布检查 故障排查 超时 复盘 "
    "单元测试 集成测试 日志排查 数据库迁移 部署 上线 配置管理 需求分析 系统设计 "
    "CAN DBC AUTOSAR Python Java Rust TypeScript SQL MQTT HTTP C++"
).split()


def task_topics(text):
    if re.search(
        r"(?:不要|不用|无需|禁止|跳过|别).{0,20}(?:推荐|资源|检索|知识库|技能|skill)|\b(?:no|skip|without|do not use)\b",
        text,
        re.I,
    ):
        return ""
    text = re.sub(
        r"\x60{3}[\s\S]*?(?:\x60{3}|$)|\x60[^\x60]*\x60|https?://\S+", " ", text
    )
    words = []
    for word in _DISCOVERY_TOPICS:
        if word.isascii():
            if word == "CAN" and not re.search(r"\bCAN\b|can总线", text):
                continue
            if not re.search(
                r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text, re.I
            ):
                continue
        elif word not in text:
            continue
        words.append(word)
    return " ".join(words[:8])


def run(api, identity, cwd, data):
    action = data["action"]
    address = urlsplit(api)
    if address.scheme != "https" and not (
        address.scheme == "http"
        and address.hostname in ("127.0.0.1", "localhost", "::1")
    ):
        raise ValueError("远程平台须使用 HTTPS")
    if action == "login":
        exe = Path(sys.executable)
        gui = exe.with_name("pythonw.exe")
        subprocess.Popen(
            [
                str(gui if gui.exists() else exe),
                str(Path(__file__).with_name("login_window.py")),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=dict(
                os.environ, SUPERCODER_API=api, TEAM_PROJECT_IDENTITY_FILE=str(identity)
            ),
        )
        return dict(message="登录后请刷新")
    device = load_device(identity, api)
    if not device.get("token"):
        raise ValueError("请先登录 Supercoder")

    def request(path, payload=None, **params):
        response = requests.request(
            "GET" if payload is None else "POST",
            api + "/desk" + path,
            json=payload,
            params=params,
            headers={"Authorization": "Bearer " + device["token"]},
            timeout=(3, 30 if path == "/search" else 8),
            allow_redirects=False,
        )
        if response.status_code == 401:
            raise ValueError("登录已失效，请重新登录")
        if response.status_code == 404:
            raise ValueError("未找到知识接口或资料，请检查平台版本")
        if response.status_code != 200:
            detail = response.json().get("detail")
            raise ValueError(
                detail if isinstance(detail, str) else "请检查填写的内容及权限"
            )
        return response.json()

    full = request("")
    if "recommendations" not in full:
        raise ValueError("请升级 Supercoder 平台后重试")
    account = full["user"]
    path, repo = identify(cwd)
    scope = hashlib.sha256(json.dumps([api, account, path, repo]).encode()).hexdigest()
    if action in ("apply", "publish", "save") and (
        data.get("scope") != scope or data.get("confirmed") is not True
    ):
        raise ValueError("账号或目录已变化，请重新核对后确认")
    snapshot = dict(
        user=account,
        projects=full["contexts"],
        recommendations=full["recommendations"],
        libraries=[],
    )
    link = resolve(api, identity, cwd, snapshot)
    project = next(
        (p for p in full["contexts"] if p["id"] == link.get("project_id")), None
    )
    directory_project = (project or {}).get("id", "")
    spaces = {t["id"]: t["name"] for t in full.get("spaces", [])}
    choices = {
        p["id"]: p for p in full["contexts"]
        if not p["repository"] or p["repository"] == repo
    }
    selected_env = data.get("sessionEnvironment")
    if selected_env:
        project = choices.get(selected_env.get("id"))
        if selected_env.get("scope") != scope or not project:
            if action != "panel":
                raise ValueError("会话环境已失效，请重新选择")
            return dict(environmentExpired=True)
        if action == "apply" and data.get("mode") in ("bind","unbind","connect","directory"):
            raise ValueError("请先在会话智能体中恢复目录环境")
    ipd = (project or {}).get("ipd")
    matches = [
        g
        for g in full["recommendations"]
        if repo and g["repository"] == repo and g.get("ipd")
    ]
    if action == "apply" and data.get("mode") == "connect":
        choices = [
            g
            for g in matches
            if g["team"] == data.get("team")
            and (
                not data.get("project_id")
                or g["ipd"].get("project_id") == data["project_id"]
            )
        ]
        if len(choices) > 1:
            raise ValueError("同一仓库关联多个项目，请选择具体项目后再关联")
        choice = choices[0] if choices else None
        if (
            ipd
            or not choice
            or choice["ipd"]["revision"] != data.get("revision")
            or (project and project["repository"] != repo)
            or data.get("project", "") != (project or {}).get("id", "")
        ):
            raise ValueError("空间或目录已变更，请刷新")
        result = request(
            "/spaces/" + choice["team"] + "/work-environment",
            dict(
                repository=repo,
                revision=data["revision"],
                context=data.get("project", ""),
            ),
            project_id=choice["ipd"].get("project_id", ""),
        )
        if not any(p["id"] == result["id"] for p in snapshot["projects"]):
            snapshot["projects"].append(
                dict(id=result["id"], repository=repo, name=choice["name"])
            )
        resolve(api, identity, cwd, snapshot, "bind", result["id"], True)
        return dict(override=None)
    if action == "apply" and data.get("mode") in ("bind", "unbind"):
        if data.get("project", "") != (project or {}).get("id", ""):
            raise ValueError("目录关联已变化，请刷新")
        resolve(
            api, identity, cwd, snapshot, data["mode"], data.get("target", ""), True
        )
        return dict(override=None)
    if action == "usage":
        if data.get("account") != account:
            raise ValueError("登录账号已变化，请刷新")
        return request("/quality/harness-usage")
    if action in ("case_options","case_save"):
        if data.get("account") != account or not full.get("harness_api_version"):
            raise ValueError("请核对登录账号并升级 Supercoder 服务")
        sid=data["item"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+",sid):
            raise ValueError("无效 Skill")
        route="/quality/harness/"+sid
        if action=="case_options":
            return dict(request(route,version=data["version"]),api=api)
        if not data.get("confirmed"):
            raise ValueError("请先确认用例")
        return request(route,dict(data["sample"],version=data["version"],turn_ref=data["turn_ref"]))
    if action == "feedback":
        if not data.get("confirmed") or data.get("account") != account:
            raise ValueError("登录账号已变化，请重新选择")
        return request("/quality", data["feedback"])

    def discover(query, intent, limit, resource="", *, market=False):
        if not full.get("resource_discovery"):
            return dict(hits=[], mode="unavailable")
        result = request(
            "/resources/search",
            dict(
                query=query[:300],
                scope="market" if market else "available",
                intent=intent,
                project=(project or {}).get("id", ""),
                limit=limit,
                resource=resource,
                capabilities_only=bool(project and not project["tools"]["search"]),
            ),
        )
        for hit in result["hits"]:
            hit["url"] = api + "/#" + hit.pop("route")
        return result

    if action in ("resource_search", "resource_recommend", "resource_detail"):
        if data.get("scope", scope) != scope:
            raise ValueError("目录或账号已变化，请刷新")
        # The installed Harness tools already accept query and id. Keep unprefixed
        # searches in the user's normal scope, including automatic recommendations.
        detail = action == "resource_detail"
        value = data.get("id" if detail else "query", "").strip()
        market = value.startswith(("市场：", "市场:", "market:"))
        if market:
            value = value.split("：" if value.startswith("市场：") else ":", 1)[1].strip()
        if detail and not value:
            raise ValueError("请选择资源")
        result = discover(
            "" if detail else value,
            "recommend" if action == "resource_recommend" else "search",
            6,
            value if detail else "",
            market=market,
        )
        if market:
            result["scope"] = "market"
        return result
    pid = (project or {}).get("id", "")
    agents = None
    active = None
    resources = {}
    turn_scope = scope + pid
    if full.get("assistants_enabled") and action in (
        "skills",
        "panel",
        "fetch_skill",
        "fetch_prompt",
        "agent_pick",
    ):
        selection = data.get("assistant")
        if selection and selection.get("scope") != scope + pid:
            selection = None
        # Older clients follow the environment. New DSH sessions explicitly opt in.
        optional = data.get("sessionAgentOnly") is True
        payload = dict(project=pid)
        if selection and not selection.get("followDefault"):
            payload.update(agent=selection["agent"], version=selection["version"])
        elif optional and not selection:
            payload.update(agent="", version=0)
        if action == "agent_pick":
            if (
                data.get("confirmed") is not True
                or data.get("scope") != scope
                or data.get("project") != pid
            ):
                raise ValueError("工作环境已变化，请重新确认")
            choice = dict(
                project=pid, agent=data.get("agent", ""), version=data.get("version", 0)
            )
            follow = dict(scope=scope + pid, followDefault=True) if optional else None
            if data.get("followDefault"):
                return dict(selection=follow)
            if data.get("persist"):
                request("/assistants/default", choice)
                return dict(selection=follow if choice["agent"] else None)
            if optional and not choice["agent"]:
                return dict(selection=None)
            result = request("/assistants/runtime", choice)
            if result["unavailable"]:
                raise ValueError("助手或依赖不可用")
            return dict(selection=dict(choice, scope=scope + pid))
        if not optional or action == "panel" or selection:
            try:
                agents = request("/assistants/runtime", payload)
            except (requests.RequestException, ValueError):
                if not optional or action not in ("panel", "skills", "fetch_skill"):
                    raise
                # Keep personal skills and knowledge independent of this optional service.
                agents = None
        active = agents["active"] if agents else None
        if active:
            turn_scope += "@" + active["id"] + ":" + str(active["version"])
            resources = {
                d["id"]: d for d in active["dependencies"] if d["status"] == "ready"
            }
            if data.get("override") or data.get("knowledgeOff"):
                for d in active["dependencies"]:
                    if d.get("kind") == "knowledge":
                        d["status"] = "scope"
        if action == "fetch_prompt":
            key = data["id"]
            if (
                data["scope"] != turn_scope
                or resources.get(key, {}).get("kind") != "prompt"
            ):
                raise ValueError("模板不在当前助手范围")
            return request("/assistants/runtime", dict(payload, component=key))
    if action in ("skills", "panel", "fetch_skill"):

        def fetch(sid, version):
            if (
                resources.get(sid, {}).get("kind") == "skill"
                and resources[sid]["version"] == version
            ):
                return request("/assistants/runtime", dict(payload, component=sid))
            current = request("/skills/runtime", project=pid, skill=sid)
            item = next(
                (s for s in current if s["id"] == sid and s["version"] == version), None
            )
            if not item:
                raise ValueError("Skill 已更新、停用或不在本项目范围")
            return item

        if action == "fetch_skill":
            if data.get("scope") != turn_scope:
                raise ValueError("目录或身份已变化")
            return dict(fetch(data["id"], data["version"]), account=account)
        skills = []
        if full.get("skills_enabled"):
            try:
                skills = request("/skills/runtime", project=pid, brief=True)
            except (requests.RequestException, ValueError):
                if action == "skills":
                    raise
                skills = None
        if active and skills is not None:
            priority = [
                dict(d, project=pid) for d in resources.values() if d["kind"] == "skill"
            ]
            skills = priority + [s for s in skills if s["id"] not in resources]
        if action == "skills":
            selected, available, warnings = choose(skills, data.get("text", ""))
            if agents and agents.get("unavailable"):
                warnings.append("原助手版本或依赖已不可用，当前使用通用助手")
            loaded = [fetch(s["id"], s["version"]) for s in selected]
            if data.get("progressive"):
                candidates = []
                query = (
                    task_topics(data.get("text", ""))
                    if data.get("discover") and not data.get("override")
                    else ""
                )
                if query and not selected:
                    try:
                        candidates = discover(query, "recommend", 3)["hits"]
                    except (requests.RequestException, ValueError):
                        pass  # Discovery must not prevent loading enabled skills.
                return dict(
                    assistant=active,
                    recommendations=candidates,
                    ipd=ipd,
                    loaded=loaded,
                    available=available,
                    warnings=warnings,
                    scope=turn_scope,
                    account=account,
                )
            return loaded
    books = {b["id"]: b for b in full["books"] if b["options"]["agent"]}

    def writable(b):
        return b["options"]["category"] != "faq" and (
            b["role"] == "lead"
            or (
                b["role"] in ("member", "contribute") and b["options"]["members_upload"]
            )
        )

    def brief(b):
        o = b["options"]
        return dict(
            id=b["id"],
            name=b["name"],
            owner=b["owner"],
            personal=b["kind"] == "personal",
            docs=b["docs"],
            wiki=b["pages"],
            description=o["description"],
            writable=writable(b),
            cloud=o["rerank"]
            or o["automation"] != "off"
            or (o["strategy"] != "keyword" and o["embedding_model"] != "local"),
        )

    if action == "apply":
        if data["mode"] == "reset":
            return dict(override=None)
        ids = list(dict.fromkeys(data["ids"]))
        if not set(ids) <= books.keys():
            raise ValueError("知识库已失效，请刷新")
        if project and not project["tools"]["search"] and ids:
            raise ValueError("请先在平台项目设置中开启知识检索")
        if data["mode"] == "directory":
            if (project or {}).get("id", "") != data.get("project", ""):
                raise ValueError("目录关联发生变化，请刷新")
            name = (project or {}).get("name") or Path(cwd).name[:65] or "工作目录"
            if not project:
                names = {p["name"].casefold() for p in full["contexts"]}
                base = name
                i = 1
                while name.casefold() in names:
                    i += 1
                    name = f"{base} ({i})"
            if not project and not ids:
                return dict(override=None)
            result = request(
                "/contexts",
                dict(
                    id=project["id"] if project else "",
                    name=name,
                    repository=project["repository"] if project else repo,
                    description=project["description"] if project else "",
                    activate=False,
                    libraries=ids,
                ),
            )
            if not project:
                snapshot["projects"].append(
                    dict(id=result["id"], repository=repo, name=name)
                )
                resolve(api, identity, cwd, snapshot, "bind", result["id"], True)
            return dict(override=None)
        if data["mode"] != "session":
            raise ValueError("无效范围")
        return dict(
            override=dict(scope=scope, ids=ids, project=(project or {}).get("id", ""))
        )
    temporary = data.get("override")
    if temporary and (
        temporary["scope"] != scope
        or temporary["project"] != (project or {}).get("id", "")
    ):
        if action in ("context", "search", "read", "catalog", "prepare"):
            raise ValueError("当前账号或目录配置已变化，请重新选择知识库")
        temporary = None
    ids = temporary["ids"] if temporary else project["libraries"] if project else []
    enabled = not project or project["tools"]["search"]
    selected = [k for k in ids if k in books and enabled]
    if action == "panel":
        return dict(
            ipd=ipd,
            assistants=agents,
            harnessApi=full.get("harness_api_version",0),
            discovery=bool(full.get("resource_discovery")),
            matches=matches if not project or project["repository"] == repo else [],
            stageResources=next(
                (
                    item["suggestions"]
                    for s in full.get("spaces", [])
                    if ipd and s["id"] == ipd["team"]
                    for item in s.get("projects", [s.get("ipd")])
                    if item and item.get("project_id")==ipd.get("project_id")
                ),
                [],
            ),
            skills=skills,
            directoryProject=directory_project,
            environmentOverride=bool(selected_env),
            spaceName=spaces.get((ipd or {}).get("team"), ""),
            projects=[
                dict(id=p["id"], name=p["name"], active=bool(p.get("active")),
                     space=spaces.get((p.get("ipd") or {}).get("team"), ""),
                     project=(p.get("ipd") or {}).get("name",""))
                for p in choices.values()
            ],
            account=account,
            scope=scope,
            folder=Path(cwd).name,
            repository=repo,
            project=project["id"] if project else "",
            name=project["name"] if project else "",
            selected=selected,
            enabled=enabled,
            temporary=bool(temporary),
            api=api,
            recommended=list(
                dict.fromkeys(
                    k
                    for g in full["recommendations"]
                    if g["repository"] == repo
                    for k in g["libraries"]
                    if k in books
                )
            ),
            books=[brief(b) for b in books.values()],
        )
    if action == "context":
        return dict(
            ipd=ipd,
            libraries=[brief(books[k]) for k in selected],
            temporary=bool(temporary),
        )
    if action in ("publish", "save"):
        title = data["title"].strip()
        text = data["body"].strip()
        if not title or not text or len(title) > 150 or len(text) > 500000:
            raise ValueError("请核对标题和正文长度")
        if action == "save":
            file = title if title.endswith(".md") else title + ".md"
            result = request(
                "/outputs",
                dict(project_id=project["id"] if project else "", name=file, body=text),
            )
            return dict(
                message=f"已保存个人成果 v{result['version']}", url=api + "/#outputs"
            )
        lid = data["library"]
        if lid not in books or not writable(books[lid]):
            raise ValueError("该库不可投稿")
        result = request("/" + lid + "/documents", dict(title=title, body=text))
        return dict(message="文档已入库", url=f"{api}/#lib/{lid}/doc/{result['id']}")
    lid = data.get("library", "")
    if lid and lid not in selected:
        raise ValueError("不在当前知识范围内")
    params = (
        dict(project_id=project["id"], active=True) if project and not temporary else {}
    )
    if action == "search":
        q = data["query"].strip()
        if not q or len(q) > 200:
            raise ValueError("请使用 1 到 200 字的查询")
        hits = []
        if params and not lid:
            hits = request("/search", q=q, **params)
            hits = [h for h in hits if h["library"] in selected]
        else:
            for key in [lid] if lid else selected:
                hits.extend(request("/search", lid=key, q=q, **params))
        return [
            dict(
                title=h["title"],
                account=account,
                book=h["book"],
                library=h["library"],
                item=h["id"],
                version=h["version"],
                kind=h["kind"],
                offset=h["offset"],
                excerpt=h["excerpt"][:1100],
                url=api + "/#lib/" + h["library"] + "/" + h["kind"] + "/" + h["id"],
            )
            for h in sorted(hits, key=lambda h: -h["score"])[:6]
        ]

    def read(lid, item, offset=0):
        if lid not in selected or not re.fullmatch("[a-zA-Z0-9_-]+", item):
            raise ValueError("请提供检索结果中的标识")
        row = request(f"/{lid}/read/{item}", **params)
        if row["kind"] == "wiki" and not books[lid]["options"]["wiki"]:
            raise ValueError("Wiki 已关闭")
        start = max(0, int(offset))
        return dict(
            library=lid,
            item=item,
            account=account,
            kind=row["kind"],
            book=books[lid]["name"],
            stale=any(e["stale"] for e in row.get("evidence", [])),
            title=row["title"],
            version=row["version"],
            refs=row["refs"],
            body=row["body"][start : start + 6000],
            length=len(row["body"]),
            url=f"{api}/#lib/{lid}/{row['kind']}/{item}",
        )

    if action == "read":
        return read(lid, data["item"], data.get("offset", 0))
    if action in ("catalog", "prepare"):
        pin = data.get("pin")
        if pin:
            if pin["scope"] != scope:
                raise ValueError("账号或目录已变更，请重新指定资料")
            return [read(pin["library"], pin["item"])]
        terms = topics(data.get("text", ""))
        entries = []
        for key in selected:
            for row in request(f"/{key}/items")["items"]:
                if row["kind"] == "wiki" and not books[key]["options"]["wiki"]:
                    continue
                entry = dict(
                    library=key,
                    item=row["id"],
                    kind=row["kind"],
                    title=row["title"],
                    version=row["version"],
                    book=books[key]["name"],
                )
                if action == "catalog":
                    entries.append(entry)
                else:
                    title = len(terms & topics(row["title"]))
                    excerpt = len(terms & topics(row["excerpt"] or ""))
                    if title or excerpt >= (1 if data.get("priority") else 2):
                        entries.append((3 * title + excerpt, entry))
        if action == "catalog":
            return dict(scope=scope, entries=entries)
        return [
            read(e["library"], e["item"])
            for _, e in sorted(entries, key=lambda pair: -pair[0])[:3]
        ]
    raise ValueError("未知操作")


if __name__ == "__main__":
    try:
        packet = json.load(sys.stdin)
        api = os.environ.get("SUPERCODER_API", "http://127.0.0.1:8030").rstrip("/")
        identity = Path(
            os.environ.get(
                "TEAM_PROJECT_IDENTITY_FILE",
                Path.home() / ".dsh/supercoder-team-identity.json",
            )
        )
        result = run(api, identity, packet["directory"], packet["data"])
        print(json.dumps(dict(result=result), ensure_ascii=False))
    except requests.RequestException:
        print(json.dumps(dict(error="平台暂不可用，可继续本地工作")))
    except ValueError as e:
        print(json.dumps(dict(error=str(e))))
    except Exception:
        print(json.dumps(dict(error="读取知识配置失败，请刷新后重试")))
