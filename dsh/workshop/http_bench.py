"""Loopback HTTP contract tests. Policies are data. No shell or user-supplied URL."""
import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import httpx

# role, redirect, number of initial busy responses, existing bytes
WORK = {
    "probe": ("monitor", 302, 0, 0),
    "news": ("article", 307, 1, 0),
    "archive": ("download", 302, 0, 5),
}
CHECKS = {
    "probe": {"probe-301": ("monitor",301,0,0), "probe-503": ("monitor",0,1,0)},
    "news": {"news-302": ("article",302,1,0), "news-404": ("article",0,0,0)},
    "archive": {"archive-307": ("download",307,0,3), "archive-200": ("download",0,0,0)},
}
HOLDOUT = {"status":("monitor",308,0,0), "story":("article",303,1,0),
           "dataset":("download",308,0,11)}
VALIDATION = tuple(key for group in CHECKS.values() for key in group)
if len(set(VALIDATION)) != len(VALIDATION) or len(set(WORK.values()) |
        {spec for group in CHECKS.values() for spec in group.values()} |
        set(HOLDOUT.values())) != len(WORK)+len(VALIDATION)+len(HOLDOUT):
    raise RuntimeError("工作、验证、留出输入必须互不重复")
# Extra independent scenarios for the longer Harness run. Keep the six historical cases stable.
GROWTH = {"limited": ("article", 302, 1, 0, 429), "timeout": ("article", 307, 1, 0, 408)}
GROWTH_VALIDATION = VALIDATION + tuple(GROWTH)
GROWTH_HOLDOUT = {"limited-308": ("article", 308, 1, 0, 429),
                  "timeout-308": ("article", 308, 1, 0, 408)}
POLICY_HELP = ("按用途提交 JSON 对象。允许的角色键仅有 monitor（探针）、article（文章客户端）、download（下载）。键为本轮已出现的角色，值为选项对象。"
    "follow 是布尔值，默认 true。retry 是允许重试一次的状态码列表，默认 []。"
    "resume 是布尔值，默认 false，开启后从本地已有字节数续传。省略的选项采用默认值。"
    "只能使用 follow、retry、resume。只提交当前角色的配置补丁，原有角色自动保留。不允许按具体用例特判。")
DATA = b"observatory-2026\nalpha,beta\n"

def policy(body, roles=("monitor","article","download")):
    rules = json.loads(body or "{}")
    if not isinstance(rules,dict) or not rules.keys() <= set(roles):
        raise ValueError("角色无效。" + POLICY_HELP)
    for rule in rules.values():
        if not isinstance(rule,dict) or not rule.keys() <= {"follow","retry","resume"}:
            raise ValueError(POLICY_HELP)
        codes = rule.get("retry",[])
        if (type(rule.get("follow",True)) is not bool or type(rule.get("resume",False)) is not bool
            or not isinstance(codes,list) or len(codes)>10
            or any(type(x) is not int or not 400<=x<=599 for x in codes)):
            raise ValueError(POLICY_HELP)
    return rules

def equivalent(left, right):
    def normalized(body):
        return {role:(rule.get("follow",True),frozenset(rule.get("retry",[])),rule.get("resume",False))
                for role,rule in policy(body).items()}
    return normalized(left)==normalized(right)


@contextmanager
def origin(role, redirect, busy, offset, fault=503):
    trace = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            start = self.path == "/start"
            requested = self.headers.get("Range","")
            body, headers = b"", {}
            if len(trace) < busy:
                code = fault
            elif start and redirect:
                code, headers = redirect, {"Location":"/final"}
            elif role=="article" and not redirect:
                code = 404
            elif requested and offset and requested==f"bytes={offset}-":
                code, body = 206, DATA[offset:]
                headers["Content-Range"]=f"bytes {offset}-{len(DATA)-1}/{len(DATA)}"
            else:
                code, body = 200, DATA
            trace.append(dict(path=self.path,status=code,range=requested,bytes=len(body)))
            self.send_response(code)
            for k,v in headers.items():
                self.send_header(k,v)
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    with HTTPServer(("127.0.0.1",0),Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval":0.01},daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/start",trace
        finally:
            server.shutdown()
            thread.join()

def execute(body, spec):
    role, redirect, busy, offset = spec[:4]
    fault = spec[4] if len(spec)==5 else 503
    rule = policy(body).get(role,{})
    prefix = DATA[:offset] if rule.get("resume") else b""
    headers = {"Range":f"bytes={len(prefix)}-"} if prefix else {}
    with origin(*spec) as (url,trace), httpx.Client(trust_env=False,timeout=3,
            follow_redirects=rule.get("follow",True),max_redirects=3) as client:
        result = client.get(url,headers=headers)
        if result.status_code in rule.get("retry",[]):
            result = client.get(url,headers=headers)
        content = (prefix if result.status_code==206 else b"") + result.content
    codes = [x["status"] for x in trace]
    if role=="monitor":
        passed = codes == [fault if busy else redirect]
    elif role=="article":
        passed = (codes==[fault]*busy+[redirect,200] and content==DATA) if redirect else codes==[404]
    else:
        passed = (codes==([redirect] if redirect else [])+[206 if offset else 200]
                  and content==DATA and sum(x["bytes"] for x in trace)==len(DATA)-offset)
    return int(not passed),dict(role=role,local_bytes=offset,requests=trace,
                                received=sum(x["bytes"] for x in trace),passed=passed)

def scenarios(body, fixed, limit):
    """Build role-specific loopback variations without using the held-out inputs."""
    rules = policy(body)
    roles = list(rules) or ["monitor", "article", "download"]
    reserved = set(WORK.values()) | set(HOLDOUT.values()) | set(GROWTH_HOLDOUT.values()) | set(GROWTH.values())
    reserved.update(spec for group in CHECKS.values() for spec in group.values())
    names = []
    for i in range(20):
        for role in roles:
            redirect = (303,307,301,302,308)[i % 5]
            busy = int((role == "monitor" and i >= 5) or (role == "article" and i < 5))
            offset = 1 + (i * 7) % (len(DATA)-1) if role == "download" else 0
            name = f"scenario-{role}-{redirect}-{busy}-{offset}"
            if (role,redirect,busy,offset) not in reserved and name not in fixed and name not in names:
                names.append(name)
                if len(names) == limit:
                    return names
    return names


def evaluate(body, case):
    if case.startswith("scenario-"):
        _,role,redirect,busy,offset = case.split("-")
        if (role not in ("monitor","article","download") or int(redirect) not in (301,302,303,307,308)
                or busy not in ("0","1") or not 0 <= int(offset) < len(DATA)):
            raise ValueError("无效的动态场景")
        return execute(body,(role,int(redirect),int(busy),int(offset)))
    specs = {k:v for group in CHECKS.values() for k,v in group.items()}
    specs.update(GROWTH)
    if case not in specs:
        raise ValueError("未登记的验收用例")
    return execute(body,specs[case])
