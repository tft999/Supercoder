"""Local, single-presenter rehearsal. Only the scripted actions are exposed."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Lock
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
os.chdir(ROOT)
os.environ.update(GIT_CONFIG_COUNT="0", PYTHONUTF8="1")
sys.path.insert(0, str(ROOT / "tests"))
import restart_chain as chain

QUEUE = "/admin/skill-reviews"
RULE = "正文 GET 遇到 503 只重试一次。404 直接返回，监控探针保留原始跳转状态。"


def prepare(base):
    (base / "content").mkdir(parents=True)
    for args in [("init",), ("config", "user.name", "Demo"),
                 ("config", "user.email", "demo@example.invalid")]:
        subprocess.run(["git", "-C", str(base), *args], check=True, capture_output=True)
    for stage in ("freeze", "review"):
        subprocess.run([sys.executable, str(ROOT / "tests/restart_chain.py"),
                        str(base), stage], check=True)
    d = json.loads((base / "progress.json").read_text("utf8"))
    demo = Demo(base)
    import db
    with db._cursor() as cur:
        for name in ("admin", "bob", "dev"):
            cur.execute("INSERT INTO users VALUES(?,?,?,?)",
                        (name, "test", "disabled", "admin" if name == "admin" else "user"))
    demo.login()
    demo.submit("alice", "/projects/" + d["pid"], d["v1"])
    version = demo.decide(True, "保留监控跳转状态")["version_id"]
    req = demo.req
    b = "/projects/" + req("bob", "/projects", dict(name="内容采集服务", owner="bob"))["project"]["id"]
    req("bob", b + "/sharing/members", dict(username="dev", role="member"), "PUT")
    req("bob", b + "/market/" + version + "/bind", dict(enable=True))
    req("bob", b + "/learning", dict(enabled=True))
    (base / "project.txt").write_text(b)
    demo.client.close()


class Demo:
    def __init__(self, base):
        self.client = chain.boot(base)
        self.state = dict(step=0)
        if (base / "project.txt").exists():
            self.b = (base / "project.txt").read_text()
            self.login()

    def login(self):
        import db
        self.tokens = {n: "Bearer " + db.issue_api_token(n)["token"]
                       for n in ("alice", "bob", "admin", "dev")}

    def req(self, user, path, data=None, method=None):
        r = self.client.request(method or ("POST" if data is not None else "GET"),
                                path, json=data, headers={"Authorization": self.tokens[user]})
        if not r.is_success:
            raise RuntimeError(path, r.status_code, r.text[:350])
        return r.json()

    def submit(self, user, project, cid):
        validate = project + "/skills/" + cid + "/validate"
        opts = self.req(user, validate, dict(confirmed=False))["preview"]["options"]
        self.req(user, validate, dict(confirmed=True, options=opts))
        self.req(user, project + "/market/submit/" + cid, dict(
            wiki="按请求用途区分 HTTP 策略", project_wiki=RULE if user == "bob" else "监控保留跳转",
            raw="正文首次请求返回 503" if user == "bob" else "探针收到 302", batch_id="demo"))
        self.review = next(x for x in self.req("admin", QUEUE) if x["id"] == cid)

    def decide(self, approve, reason):
        return self.req("admin", QUEUE + "/" + self.review["id"] + "/decision",
                        dict(approve=approve, digest=self.review["reviewed_digest"], reason=reason))

    def run(self, retry):
        from dsh.workshop import http_bench as bench
        def call(path, data=None):
            return self.req("dev", self.b + path, data)
        tid = call("/skill-cycle", dict(action="start", title=chain.TITLE +
                   (" 新站点验收" if retry else " 正文采集异常")))["id"]
        task = "/tasks/" + tid
        skill = call(task + "/skills")["active"][0]
        body = skill["body"]
        specs = [("新站点正文", ("article",308,1,0)), ("监控探针", ("monitor",307,0,0)),
                 ("失效链接", bench.CHECKS["news"]["news-404"])] if retry else [("新闻正文", bench.WORK["news"])]
        checks = [bench.execute(body, spec)[1] for _, spec in specs]
        passed = all(x["passed"] for x in checks)
        raw = []
        for event in [dict(seq=1, kind="patch", content=body, required_checks=["http"]),
                      dict(seq=2, kind="test", content="http\n" + json.dumps(checks),
                           phase="final", exit_code=int(not passed),
                           skill_id=skill["candidate_id"], skill_digest=skill["digest"])]:
            raw.append(call(task + "/events", dict(run_id="run-" + tid,
                       patch_digest=hashlib.sha256(body.encode()).hexdigest(), **event))["raw_id"])
        call("/skill-cycle", dict(action="finish", task_id=tid,
             outcome="success" if passed else "failure", reason="验收通过" if passed else "503 未恢复"))
        if not retry:
            self.task = self.b + task
            self.raw = raw
        self.state["after" if retry else "before"] = dict(id=tid, body=body,
            tests=[dict(name=name, codes=[r["status"] for r in test["requests"]], ok=test["passed"])
                   for (name,_),test in zip(specs,checks)])

    def preview(self):
        self.preview_id = self.req("dev", self.task + "/digest/preview", dict(proposal=dict(
            op="create", title="正文请求的重试边界", body=RULE,
            source_refs=self.raw, reason="正文收到 503 后采集终止")))["id"]

    def propose(self):
        import llm
        from dsh.workshop import http_bench as bench
        page = self.req("bob", self.task + "/digest/" + self.preview_id + "/decision",
                        dict(approve=True, confirmed_by="bob"))
        self.state["revision"] = page["revision"]
        fake = llm.FakeLLM(json.dumps(dict(items=[dict(title=chain.TITLE,
            body=json.loads(chain.V2), pages=["P1"], reason="正文 503 恢复")])))
        with patch.object(llm, "get_llm", return_value=fake):
            cid = self.req("bob", self.b + "/market/propose", dict(consent=True,
                task_id=self.task.rsplit("/",1)[1], cases=list(bench.VALIDATION),
                request_id="first"))["ids"][0]
        self.submit("bob", self.b, cid)
        report = self.review["report"]
        self.state["eligible"] = report["eligible"]
        self.state["cases"] = [{k:x[k] for k in ("case","baseline","candidate")}
                               for x in report["checks"]["fixed"]]

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
lock = Lock()


def reset():
    global demo
    if "demo" in globals():
        demo.client.close()
    demo = Demo(shutil.copytree(seed, Path(tempfile.mkdtemp(dir=root)) / "work"))
    demo.state.update(rule=RULE, session=os.urandom(8).hex())


@app.get("/")
def home():
    return FileResponse(HERE / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/state")
def state():
    with lock:
        return demo.state.copy()


@app.post("/{action}")
def act(action: str, x_session: str = Header(...)):
    with lock:
        s = demo.state
        if x_session != s["session"]:
            raise HTTPException(409)
        if action == "reset":
            reset()
            return demo.state.copy()
        if action == "run" and s["step"] == 0:
            demo.run(False)
        elif action == "share" and s["step"] == 1:
            demo.preview()
        elif action == "submit" and s["step"] == 2:
            demo.propose()
        elif action in ("approve", "reject") and s["step"] == 3:
            ok = action == "approve"
            if ok and not s["eligible"]:
                raise HTTPException(409)
            s["reason"] = "正文恢复，探针与 404 无回退。归档另案处理。" if ok else "请补充归档下载失败的影响分析。"
            demo.decide(ok, s["reason"])
            s["approved"] = ok
        elif action == "verify" and s["step"] == 4 and s["approved"]:
            demo.run(True)
        else:
            raise HTTPException(409)
        s["step"] += 1
        return s.copy()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="supercoder-role-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        seed = root / "seed"
        prepare(seed)
        reset()
        uvicorn.run(app, host="127.0.0.1", port=8032)
