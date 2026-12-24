"""Local per-account outbox. Only normalized receipts cross the MCP boundary."""
import hashlib
import json
from pathlib import Path
import re
import uuid

ROOT = Path.home() / ".dsh" / "team-project-capture"
TOOLS = {"read","read_image","write","edit","apply_patch","glob","grep","ls","bash",
         "pwsh","shell","exec_command","run_code","str_replace_editor","spawn_agent"}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def index(api, user, project, task):
    return ROOT / (sha(json.dumps([api,user,project,task])) + ".json")


def begin(key, command, files, label, skill=None):
    if not command.strip() or not files or len(files)>30 or len(set(files))!=len(files):
        raise ValueError("指定一个前台检查命令和 1–30 个不重复的工作区相对文件")
    if not re.fullmatch(r"[\w .-]{1,100}", label) or label.strip()!=label:
        raise ValueError("检查名只允许字母、文字、数字、空格、点、横线及下划线")
    if any(not f or ":" in f or f.startswith(("/","\\")) or
           any(p in ("",".","..") for p in f.replace("\\","/").split("/")) for f in files):
        raise ValueError("只能指定工作区内的相对文件")
    ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
    spec = dict(command=sha(command.strip()), files=sha(json.dumps(files,ensure_ascii=False)),
                label=label, skill_id=skill["candidate_id"] if skill else "",
                skill_digest=skill["digest"] if skill else "")
    if key.exists():
        old = json.loads(key.read_text("utf8"))
        if any(old["spec"][k]!=spec[k] for k in ("command","files","label")):
            raise ValueError("此任务已有采集范围。请沿用原范围，或明确取消未同步的本地记录")
        data = old
    else:
        data = dict(run="desktop_"+uuid.uuid4().hex,spec=spec)
        path(data).touch(mode=0o600,exist_ok=False)
        with key.open("x",encoding="utf8") as f:
            json.dump(data,f)
    rows = read(data)
    return dict(run=data["run"],count=len(rows),checks=sum("exit" in row for row in rows))


def path(data):
    if not re.fullmatch("desktop_[a-f0-9]{32}",data["run"]):
        raise ValueError("无效采集编号")
    return ROOT / (data["run"]+".jsonl")


def read(data):
    log = path(data)
    if log.stat().st_size>512*1024:
        raise ValueError("采集超过上限，请核对本地记录")
    rows = [json.loads(line) for line in log.read_text("utf8").splitlines()]
    if any(row["n"]!=i for i,row in enumerate(rows)):
        raise ValueError("采集序号中断，请核对本地记录")
    return rows


def events(data, rows):
    checks = 0
    spec = data["spec"]
    for row in rows:
        tool = row["tool"]
        if tool not in TOOLS or type(row["ok"]) is not bool:
            raise ValueError("采集工具或状态无效")
        if "exit" not in row:
            yield dict(kind="tool_result",tool=tool,content="completed" if row["ok"] else "error")
            continue
        code = row["exit"]
        digest = row["hash"]
        if type(code) is not int or not re.fullmatch("[a-f0-9]{64}",digest):
            raise ValueError("检查缺少退出码或文件摘要")
        if checks:
            yield dict(kind="patch",tool="desktop",content="Declared files SHA-256",
                       required_checks=[spec["label"]],patch_digest=digest)
        test = dict(kind="test",tool=tool,content=spec["label"],exit_code=code,
                    patch_digest=digest,phase="final" if checks else "baseline")
        version = row.get("version",spec)
        if version and version["skill_id"] and checks:
            if row.get("variant")=="original":
                test["content"]+="\n原样使用已发布的 HTTP 策略"
            elif row.get("variant")=="adapted":
                test["content"]+="\n本地策略与发布版不同，结果不能归为原版能力"
            test.update(skill_id=version["skill_id"],skill_digest=version["skill_digest"])
        yield test
        checks += 1


def flush(key, send, require_pass=False):
    data = json.loads(key.read_text("utf8"))
    rows = read(data)
    payloads = list(events(data,rows))
    if not payloads:
        raise ValueError("未收到桌面工具回执，请检查 Team Project 插件及任务绑定")
    if require_pass:
        ready = path(data).with_suffix(".jsonl.ready")
        final = next((p for p in reversed(payloads) if p.get("phase")=="final"),None)
        if not final or final["exit_code"] != 0 or not ready.exists():
            raise ValueError("请重连本任务采集并执行基线与复测，成功提交前需由桌面核对文件")
        ticket = json.loads(ready.read_text("utf8"))
        ready.unlink()
        if ticket != dict(count=len(rows),hash=final["patch_digest"]):
            raise ValueError("桌面核对结果已过期，请重新验收")
    for seq, payload in enumerate(payloads):
        reply = send(dict(run_id=data["run"],seq=seq,**payload))
        if not reply.ok or not reply.json().get("raw_id"):
            raise ValueError(f"第 {seq+1} 条回执未确认（HTTP {reply.status_code}），保留本地记录")
    if read(data)!=rows:
        raise ValueError("同步期间新增了工具事件，请重试")
    return dict(events=len(payloads),checks=sum(p["kind"]=="test" for p in payloads))


def clear(key):
    data = json.loads(key.read_text("utf8"))
    path(data).with_suffix(".jsonl.ready").unlink(missing_ok=True)
    path(data).unlink(missing_ok=True)
    key.unlink(missing_ok=True)
