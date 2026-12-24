"""Local workspace associations. No paths, chat text or login tokens are stored."""

from contextlib import closing
import hashlib
import json
import re
import sqlite3


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def run(api, user, identity, workspace, session, args, request):
    if not all(re.fullmatch("[0-9a-f]{64}", key) for key in [workspace, session]):
        raise ValueError("工作区标识无效")
    scope = fingerprint(api, user, workspace)
    with closing(
        sqlite3.connect(identity.with_name("team-workspaces.db"), timeout=10)
    ) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS links(
            scope TEXT, pid TEXT, PRIMARY KEY(scope,pid))""")
        db.execute("""CREATE TABLE IF NOT EXISTS declined(
            scope TEXT,pid TEXT,version TEXT, PRIMARY KEY(scope,pid,version))""")
        return act(db, scope, session, user, args, request)


def act(db, scope, session, user, args, request):
    if args.get("expected_account", user) != user:
        raise ValueError("账号已切换，请重新打开工作区核对")
    action = args.get("action", "open")
    if action not in {
        "open",
        "bind",
        "create",
        "unbind",
        "begin",
        "resume",
        "pause",
        "deliver",
        "use",
        "decline",
        "remember_again",
        "learning",
    }:
        raise ValueError("未知操作")
    approved = args.get("confirmed") is True
    if (
        action
        in {"bind", "create", "unbind", "use", "decline", "remember_again", "learning"}
        and not approved
    ):
        raise ValueError("请先确认本次操作范围")
    projects = {r["id"]: r["name"] for r in request("/projects")}
    links = [
        r[0]
        for r in db.execute("SELECT pid FROM links WHERE scope=?", (scope,))
        if r[0] in projects
    ]
    pid = args.get("project_id", "")
    title = args.get("title", "").strip()
    if action == "create":
        name = args.get("name", "").strip()
        if not name or len(name) > 180 or not name.isprintable():
            raise ValueError("请提供单行项目名称")
        p = request("/projects", dict(name=name, owner=user, unique_for_owner=True))[
            "project"
        ]
        if p["owner"] != user or p["name"] != name:
            raise ValueError("创建回执不匹配，请核对项目列表")
        pid = p["id"]
        projects[pid] = name
    if action == "unbind":
        with db:
            db.execute("DELETE FROM links WHERE scope=? AND pid=?", (scope, pid))
            db.execute("DELETE FROM declined WHERE scope=? AND pid=?", (scope, pid))
        return dict(state="unbound", project_id=pid)
    if action in ("bind", "create"):
        if pid not in projects:
            raise ValueError("项目不可访问")
        with db:
            db.execute("INSERT OR IGNORE INTO links VALUES(?,?)", (scope, pid))
        if pid not in links:
            links.append(pid)
    if not pid:
        exact = [k for k in links if projects[k] in title]
        if len(exact) == 1:
            pid = exact[0]
        elif len(links) == 1:
            pid = links[0]
    if not pid:
        return dict(
            state="choose",
            account=user,
            projects=[
                dict(id=k, name=v, bound=k in links) for k, v in projects.items()
            ],
        )
    if pid not in links:
        raise ValueError("请先核对项目权限和此目录的关联")
    base = "/projects/" + pid
    detail = request(base)
    role = request(base + "/sharing")["role"]
    if role not in ("owner", "reviewer", "member"):
        raise ValueError("请先启用项目成员权限")
    learning = detail.get("background_learning", False)
    if action == "learning":
        mode = args.get("mode")
        if mode not in ("wiki", "validate", "off"):
            raise ValueError("请选择整理范围")
        cases = request(base + "/learning")["defaults"] if mode == "validate" else []
        if mode == "validate" and not cases:
            raise ValueError("请在项目设置选择独立用例")
        learning = request(
            base + "/learning", dict(enabled=mode != "off", cases=cases)
        )["enabled"]
    result = dict(
        project_id=pid,
        name=projects[pid],
        account=user,
        role=role,
        learning=learning,
        project_url="/?project=" + pid,
        bound=True,
        scope=fingerprint(scope, pid),
        state="ready",
    )
    # Tag the platform task by a per-project opaque workspace prefix and a session digest.
    tag = "dsh:" + fingerprint(scope, pid)[:24] + ":"
    sid = tag + session[:24]
    tasks = [
        t
        for t in request(base + "/tasks")
        if t["owner"] == user
        and t["task_kind"] == "work"
        and (t.get("agent_session_id") or "").startswith(tag)
    ]
    opened = {t["id"]: t for t in tasks if t["status"] == "open"}
    result["unfinished"] = [
        dict(
            id=t["id"],
            title=t["title"],
            same_session=t["agent_session_id"] == sid,
            paused=t.get("desktop_state") == "paused",
        )
        for t in opened.values()
    ]
    tid = args.get("task_id", "")
    if action in ("deliver", "pause", "resume"):
        if tid not in opened:
            raise ValueError("任务未开放或不属于当前账号和工作区")
        if action == "pause":
            request(
                base + "/tasks/" + tid + "/activity", dict(session=sid, state="paused")
            )
            return dict(
                state="paused",
                project_id=pid,
                task_id=tid,
                message="任务已暂停，未交付。请告知用户已保留进度，等待继续。",
            )
        if action == "deliver":
            summary = args.get("summary", "").strip()
            if not summary:
                raise ValueError("请提供脱敏交付摘要")
            outcome = args.get("outcome", "success")
            if outcome not in ("success", "partial", "failure"):
                raise ValueError("交付状态无效")
            response = request(
                base + "/skill-cycle",
                dict(
                    action="finish",
                    agent_session_id=sid,
                    task_id=tid,
                    reason=summary,
                    outcome=outcome,
                    text="tool-counts:" + json.dumps(args.get("counts", {})),
                    used_references=args.get("used_references", []),
                ),
            )
            if response.get("status") != "done":
                raise ValueError("请重新核对交付状态")
            return dict(
                state="delivered",
                project_id=pid,
                task_id=tid,
                learning=response.get("background_learning", False),
                acceptance=response.get("execution",{}).get("acceptance"),
                project_url=result["project_url"],
            )
    key = (scope, pid)
    if action == "remember_again":
        with db:
            db.execute("DELETE FROM declined WHERE scope=? AND pid=?", key)
    market = request(base + "/market/discover", query=title[:240])
    if action in ("use", "decline"):
        versions = args.get("versions", [])
        choices = {x["version_id"]: x for x in market["matches"]}
        if not versions or any(v not in choices for v in versions):
            raise ValueError("候选版本已变化，请重新核对")
        if action == "decline":
            with db:
                db.executemany(
                    "INSERT OR IGNORE INTO declined VALUES(?,?,?)",
                    [(*key, v) for v in versions],
                )
        else:
            group = []
            for vid in dict.fromkeys(versions):
                replacement = choices[vid].get("replace", "")
                if replacement and replacement not in args.get("replace", []):
                    raise ValueError("升级需核对并确认原版本")
                group.append(
                    dict(
                        version_id=vid,
                        enable=True,
                        refs=args.get("refs", []),
                        replace=replacement,
                    )
                )
            request(base + "/market/adopt", dict(choices=group))
        market = request(base + "/market/discover", query=title[:240])
    declined = {
        r[0]
        for r in db.execute("SELECT version FROM declined WHERE scope=? AND pid=?", key)
    }
    result["matches"] = [
        x for x in market["matches"] if x["version_id"] not in declined
    ]
    result["references"] = [
        r for r in market["references"] if not r["revoked"] and not r["updated"]
    ]
    result["decision"] = market["decision"]
    if action == "resume":
        task = opened[tid]
        title = task["title"]
    elif action != "begin":
        return result
    if not title:
        raise ValueError("请概括当前工作")
    if action == "begin" and result["matches"] and not args.get("independent"):
        return dict(result, state="ask_reuse")
    same = [x for x in opened.values() if x["title"] == title]
    if action == "begin":
        if len(same) > 1:
            return dict(result, state="choose_task")
        if same:
            task = same[0]
        else:
            task = request(
                base + "/skill-cycle",
                dict(action="start", title=title, mode="auto", agent_session_id=sid),
            )
    tid = task["id"]
    result["learning"] = request(
        base + "/tasks/" + tid + "/activity", dict(session=sid, state="working")
    )["learning"]
    search = request(
        base + "/skill-step", dict(action="search", task_id=tid, query=(market.get("preferred","")+" "+title).strip()[:240])
    )
    hits = search["selected"]
    if not hits:
        request(
            base + "/skill-step",
            dict(
                action="skip",
                task_id=tid,
                receipt=search["receipt"],
                reason="当前工作没有匹配的项目技能",
            ),
        )
    return dict(
        result,
        state="working",
        task_id=tid,
        title=task["title"],
        skills=hits,
        receipt=search["receipt"] if hits else None,
    )
