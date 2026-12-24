"""Live Windows Harness role test. Requires DEEPSEEK_API_KEY. Uses only synthetic data."""
import hashlib, json, os, secrets, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
import requests, uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"mcp_server")]
from run import team, add_user
from device_store import save_device
import workspace_flow

cli = Path(os.environ["LOCALAPPDATA"])/"Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd"
folder = Path(tempfile.mkdtemp(prefix="roles-",dir=ROOT/".tmp"))
print(folder,flush=True)
os.environ.update(LLM_PROVIDER="deepseek",EMBEDDING_PROVIDER="fake",SKILL_EMBEDDING_PROVIDER="fake",
                  STAGE_CONSOLIDATION_AUTO="0",WIKISKILL_EVALUATOR="offer_check:evaluate")
assert os.environ.get("DEEPSEEK_API_KEY")
app=team(folder/"service")
sock=socket.socket()
sock.bind(("127.0.0.1",0))
url=f"http://127.0.0.1:{sock.getsockname()[1]}"
server=uvicorn.Server(uvicorn.Config(app,log_level="error"))
threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True).start()
while not server.started: time.sleep(.1)
if "--browser" in sys.argv:
    (folder/"url").write_text(url,"utf8")
record=[]
def log(*args):
    print(*args,flush=True)
    record.append(args)
    (folder/"report.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),"utf8")

class Account:
    def __init__(self,user):
        self.name=user
        password=secrets.token_urlsafe(18)
        if "--browser" in sys.argv:
            (folder/(user+".login")).write_text(password,"utf8")
        add_user(user,"admin" if user=="admin" else "user",password=password)
        self.http=requests.Session()
        res=self.http.post(url+"/auth/login",json=dict(username=user,password=password),timeout=10)
        res.raise_for_status()
        ident=res.json()
        self.http.headers["Authorization"]="Bearer "+ident["token"]
        self.home=folder/user
        self.home.mkdir()
        self.identity=self.home/"device.json"
        save_device(self.identity,url,ident,False)
    def call(self,path,data=None,*,method=None,query=None,deny=False):
        r=self.http.request(method or ("GET" if data is None else "POST"),url+path,
            json=data,params={"query":query} if query else None,timeout=120)
        if deny:
            log(self.name,path,r.status_code)
            assert r.status_code in (403,404),r.status_code
            return
        assert r.ok,(self.name,path,r.status_code,r.text[:300])
        return r.json()

def setup(owner,name,workers):
    pid=owner.call("/projects",dict(name=name,owner=owner.name))["project"]["id"]
    path="/projects/"+pid
    for w in workers:
        owner.call(path+"/sharing/members",dict(username=w.name,role="member"),method="PUT")
    owner.call(path+"/learning",dict(enabled=True,profile="http",method_title="HTTP 客户端策略",
        auto_wiki=True,auto_submit=True,skill_learning=True,capture_tests=True,auto_upgrade=True))
    log(owner.name,"configured",name,pid)
    return path

def employee(w,path,case,msg):
    work=ROOT/".tmp"/("work-"+folder.name+"-"+w.name)/case
    work.mkdir(parents=True)
    source=ROOT/"demo-materials/http-team"/case
    (work/"policy.json").write_text("{}","utf8")
    (work/"check.py").write_text((source/"check.py").read_text("utf8").replace(
        'here.parents[2] / "dsh" / "workshop"','here / "sdk"'),"utf8")
    (work/"sdk").mkdir()
    sdk=(ROOT/"dsh/workshop/http_bench.py").read_text("utf8")
    # The employee gets the runtime library, never independent evaluation inputs.
    (work/"sdk/http_bench.py").write_text(sdk[:sdk.index("WORK =")] + sdk[sdk.index("POLICY_HELP ="):sdk.index("def scenarios(")],"utf8")
    before={p:p.read_bytes() for p in work.rglob("*.py")}
    scope=hashlib.sha256(str(work.resolve()).lower().encode()).hexdigest()
    workspace_flow.run(url,w.name,w.identity,scope,"1"*64,
        dict(action="bind",confirmed=True,project_id=path.split("/")[-1]),w.call)
    template=(ROOT/"dsh/team-project/cordis.patch.yml.template").read_text("utf8")
    overlay=template.split("    - id: preset-team-project")[0].replace("__PYTHON__",Path(sys.executable).as_posix()).replace("__SUPERCODER_ROOT__",ROOT.as_posix()).replace("http://127.0.0.1:8030",url)
    overlay=overlay.replace("          SUPERCODER_API:",f"          TEAM_PROJECT_IDENTITY_FILE: '{w.identity.as_posix()}'\n          SUPERCODER_API:")
    overlay+="    - id: team-project-workflow\n      name: '"+(ROOT/"dsh/team-project/guard.mjs").as_uri()+"'\n"
    prefix=template.split("prefix: |-")[1].split("          - id: team-project-workflow")[0]
    overlay+="- id: system-prompt\n  config:\n    personaPrefix: |- "+prefix
    config=w.home/"patch.yml"
    config.write_text(overlay,"utf8")
    home=w.home/"harness"
    skill=home/"skills/team-project"
    skill.mkdir(parents=True)
    shutil.copyfile(ROOT/"dsh/skills/team-project/SKILL.md",skill/"SKILL.md")
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","PATH","COMSPEC","USERPROFILE","LOCALAPPDATA","APPDATA","PATHEXT","WINDIR","TEMP","TMP","DEEPSEEK_API_KEY")}
    env.update(DSH_HOME=str(home),PYTHONUTF8="1",PATH=str(Path(sys.executable).parent)+";"+env["PATH"])
    log(w.name,"request",msg)
    with (w.home/"run.jsonl").open("wb") as out,(w.home/"stderr").open("wb") as err:
        r=subprocess.run([str(cli),"headless","--patch",str(config),"--json","--permission-mode","workspace-write","--approval-policy","never","-"],cwd=work,env=env,input=msg.encode(),stdout=out,stderr=err,timeout=360)
    events=[json.loads(l) for l in (w.home/"run.jsonl").read_text("utf8").splitlines() if l.startswith("{")]
    log(w.name,"tools",[e["tool"] for e in events if e["type"]=="tool_call"])
    log(w.name,"answer",[e.get("text","") for e in events if e["type"]=="final"])
    assert r.returncode==0
    assert all(p.read_bytes()==v for p,v in before.items())
    check=subprocess.run([sys.executable,"check.py"],cwd=work,capture_output=True)
    log(w.name,"independent rerun",check.stdout.decode().strip())
    assert check.returncode==0
    tasks=[t for t in w.call(path+"/tasks") if t["owner"]==w.name and t["task_kind"]=="work"]
    assert len(tasks)==1 and tasks[0]["status"]=="done",[(t["title"],t["status"]) for t in tasks]
    trace=w.call(path+"/tasks/"+tasks[0]["id"]+"/trace")
    assert trace["acceptance"]["status"]=="passed" and bool(trace["skill_feedback"])==(case!="A-monitor")
    log(w.name,"acceptance",trace["acceptance"]["status"],len(trace["raw"]))
    return tasks[0]["id"],json.loads((work/"policy.json").read_text("utf-8-sig"))

def wait_report(owner,path,tid):
    for _ in range(120):
        job=next(j for j in owner.call(path+"/learning")["jobs"] if j["task_id"]==tid)
        if job["state"] in ("failed","review","closed","reports"):
            log(owner.name,"job",job)
            assert job["state"]=="reports"
            return
        time.sleep(2)
    raise TimeoutError(tid)

def publish(admin,n):
    queue="/admin/skill-reviews"
    items=[x for x in admin.call(queue) if x["state"]=="pending"]
    assert len(items)==1
    x=items[0]
    report=x["report"]
    log(admin.name,"review",x["title"],report["before"],report["after"],report["regressions"])
    assert report["eligible"] and report["after"]==3+n and not report["regressions"] and not x["raw"] and not x["project_wiki"]
    if "--browser" in sys.argv:
        log("browser","waiting for admin",n)
        for _ in range(210):
            if any(row["id"]==x["id"] and row["state"]=="published" for row in admin.call(queue)):
                catalog=admin.call("/market/skills")
                return next(s["id"] for s in catalog if s["title"]==x["title"]),json.loads(x["body"])
            time.sleep(2)
        raise TimeoutError("admin")
    result=admin.call(queue+"/"+x["id"]+"/decision",dict(approve=True,digest=x["reviewed_digest"],reason="独立检查提升，旧用例无退化，未通过的下载场景不在承诺范围内。"))
    assert result["number"]==n
    log(admin.name,"published",result)
    return result["skill_id"],json.loads(x["body"])

def test():
    a,b,c,oa,ob,admin=map(Account,["devA","devB","devC","leadA","leadB","admin"])
    pa=setup(oa,"监控服务",[a])
    pb=setup(ob,"内容采集",[b,c])
    for user in [a,oa]:
        user.call("/admin/skill-reviews",deny=True)
    for user in [admin,b,ob]:
        user.call(pa+"/tasks",deny=True)
    a.call(pa+"/learning",dict(enabled=False),deny=True)
    a.call(pa+"/sharing/members",dict(username=b.name,role="reviewer"),method="PUT",deny=True)
    tid,_=employee(a,pa,"A-monitor","监控探针自动跟随跳转，导致看不到原始状态码。帮我修好并测试。")
    wait_report(oa,pa,tid)
    sid,_=publish(admin,1)
    tid,_=employee(b,pb,"B-news","新闻正文偶尔遇到 503 就采集失败，请让它重试一次，404 不重试，别影响监控。修好后跑测试。")
    c.call(pb+"/tasks/"+tid+"/trace",deny=True)
    assert not c.call(pb+"/tasks")
    assert set(c.call(pb+"/learning"))=={"enabled","check"}
    c.call(pb+"/raw",deny=True)
    b.call(pb+"/work-review",deny=True)
    wait_report(ob,pb,tid)
    for _ in range(45):
        space=admin.call("/skills/"+sid+"/space")
        assert not space["raw"]
        pending=[n for n in space["notes"] if n["state"]=="pending"]
        if pending:
            note=pending[0]
            log("admin","skill wiki",note["body"],note["checks"])
            assert note["automatic"] and note["checks"]
            assert all(x["number"]==1 for x in note["checks"])
            bounded="无法确定原因" in note["body"] and "本地修改版" in note["body"]
            admin.call("/admin/skills/"+sid+"/notes/"+note["id"],dict(approve=bounded,
                reason="仅限观察结果" if bounded else "请区分原版和修改版，不得推断因果"))
            assert bounded and {x["passed"] for x in note["checks"]}=={0,1}
            break
        time.sleep(2)
    assert pending
    sid2,body=publish(admin,2)
    assert sid==sid2
    tid,policy=employee(c,pb,"C-site","帮我接入新站点，沿用团队现有方法，跑一下验收测试。")
    assert policy==body
    assert len(c.call(pb+"/tasks"))==1
    assert not admin.call("/projects")
    assert not admin.call("/skills/"+sid+"/space")["raw"]
    data=ob.call("/skills/"+sid+"/space")
    log("leadB","skill usage",data["discovery"],[(x["number"],x["exit_code"]) for x in data["raw"]])
    assert {r["number"] for r in data["raw"]}=={1,2}
    log("PASS","role separation and reuse")

try:
    test()
finally:
    server.should_exit=True
    for login in folder.glob("*.login"):
        login.unlink()
