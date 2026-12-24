"""Desktop bridge through project and skill learning, isolated SQLite and real HTTP checks."""
import os, sys, json, tempfile, subprocess, hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import restart_chain as chain


def check(base, live=False):
    (base/"content").mkdir()
    for args in [("init",),("config","user.name","Test"),("config","user.email","test@example.invalid")]:
        subprocess.run(["git","-C",str(base),*args],check=True,capture_output=True)
    client=chain.boot(base)
    os.environ.update(WIKISKILL_EVALUATOR="offer_check:evaluate", LLM_PROVIDER="deepseek" if live else "none")
    sys.path.insert(0,str(chain.ROOT/"mcp_server"))
    import server,team_capture,learning,llm,skill_maintainer,skill_market,task_trace
    from dsh.workshop import http_bench
    server.IDENTITY_FILE=base/"identity.json"
    server.USER="alice"
    team_capture.ROOT=base/"capture"

    def request(method,url,**kwargs):
        kwargs.pop("allow_redirects",None)
        res=client.request(method.__name__,url.removeprefix(server.API),**kwargs)
        res.ok=res.is_success
        if not res.ok:
            print(res.status_code,res.text[:250])
        return res
    server._team_request=request
    def work(action,**kw):
        result=json.loads(server.workspace_flow.__wrapped__(scope,"e"*64,json.dumps(dict(action=action,**kw))))
        assert result["state"]!="error",result
        return result
    def call(path,data=None):
        res=client.get(url+path) if data is None else client.post(url+path,json=data)
        assert res.is_success,res.text[:300]
        return res.json()

    releases = []
    published_body = published = None
    for i,title in enumerate(["保留探针原始状态","修复新闻正文偶发失败","接入新站点"]):
        scope=str(i)*64
        if i<2:
            pid=work("create",name=title,confirmed=True)["project_id"]
            url="/projects/"+pid
            setting=call("/learning",dict(enabled=True,profile="http",method_title=chain.TITLE,
                capture_tests=True,auto_wiki=True,auto_submit=True,auto_upgrade=True,skill_learning=True))
            assert setting["cases"]==list(http_bench.VALIDATION) and setting["skill_wiki"]["enabled"]
        else:
            work("bind",project_id=pid,confirmed=True)
        r=work("begin",title=title)
        assert r["state"]=="working" and len(r["skills"])==int(i>0),r
        tid=r["task_id"]
        version=None
        if i:
            assert published is not None and published_body is not None
            step=dict(task_id=tid,receipt=r["receipt"],skill_id=r["skills"][0]["id"])
            fetched=call("/skill-step",dict(step,action="fetch"))
            assert fetched["body"]==published_body
            policy=json.loads(fetched["body"])
            assert policy["monitor"]["follow"] is False,policy
            if i==2:
                assert policy["article"]["retry"]==[503],policy
            applied=call("/skill-step",dict(step,action="apply",reason="按实际发布的 HTTP 策略执行"))
            version=dict(skill_id=applied["skill_id"],skill_digest=applied["digest"])
        key=team_capture.index(server.API,"alice",pid,tid)
        log=team_capture.path(json.loads(key.read_text()))
        bodies=["",chain.V1] if not i else ["",fetched["body"],chain.V2] if i==1 else ["",fetched["body"]]
        for j,body in enumerate(bodies):
            spec=[http_bench.WORK["probe"],http_bench.WORK["news"],("article",308,1,0)][i]
            code,_=http_bench.execute(body,spec)
            digest=hashlib.sha256(body.encode()).hexdigest()
            with log.open("a") as f:
                print(json.dumps(dict(n=j,tool="pwsh",ok=not code,exit=code,hash=digest,version=version)),file=f)
        assert code==0
        log.with_suffix(".jsonl.ready").write_text(json.dumps(dict(count=len(bodies),hash=digest)))
        summary=["监控保留原始 302，monitor.follow 设为 false，不跟随跳转。",
                 "监控仍然不跟随跳转。正文 503 失败，增加一次 article.retry=[503] 后经过 307 到 200。404 不重试。",
                 "新站点沿用第二版，503 重试后 308 跳转获取正文。"][i]
        receipt=work("deliver",task_id=tid,summary=summary)
        assert receipt["acceptance"]["status"]=="passed" and not key.exists(),receipt
        trace=task_trace.get(pid,tid)
        with patch.object(server, "_SELECTED_PROJECT", pid):
            assert json.loads(server.task_trace.__wrapped__(tid)) == trace
            record = json.loads(server.task_trace.__wrapped__(tid, include_knowledge=True))
            assert record == call("/tasks/" + tid + "/record")
            assert record["trace"] == trace and record["runs"]
        assert bool(trace["skill_feedback"])==bool(i)
        used = record["skills"]["used"]
        assert not record["skills"]["created"]
        if i:
            assert len(used) == 1 and used[0]["release"]["version_id"] == published["version_id"]
            assert used[0]["passed"] + used[0]["failed"] > 0
        else:
            assert not used
        print("delivery",i+1,receipt["acceptance"]["status"],flush=True)
        if i==2:
            break
        wiki=dict(op="create",title=title,body=summary,source_refs=["R1","R2"],reason="验证新方法")
        proposal=dict(items=[dict(title="HTTP 策略",body=json.loads(bodies[-1]),pages=["P1"],reason=summary)])
        note=dict(lessons=[],counterexamples=[],boundaries=[dict(text="仅依据检查回执，需核对适用边界",refs=["R1","R2"])],changes=[])
        outputs=iter([wiki,proposal,note])
        fake=llm.FakeLLM(lambda *a,**kw:json.dumps(next(outputs)))
        with patch.object(llm,"get_llm",llm.get_llm if live else lambda:fake):
            assert learning.tick()
            jobs=call("/learning")["jobs"]
            assert jobs[0]["state"]=="queued",jobs
            assert learning.tick()
            jobs=call("/learning")["jobs"]
            assert jobs[0]["state"]=="reports",jobs
            if i:
                assert skill_maintainer.tick()
                import project_knowledge as pk
                from contextlib import closing
                with closing(pk._connect()) as c:
                    assert c.execute("SELECT count(*) FROM skill_notes WHERE state='pending'").fetchone()[0]==1
        pending=[x for x in skill_market.queue() if x["state"]=="pending"]
        assert len(pending)==1,(pending,jobs)
        packet=pending[0]
        path = url + "/tasks/" + tid + "/record"
        candidate = client.get(path).json()["skills"]["created"][0]
        assert candidate["candidate_id"] == packet["id"] and candidate["eligible"]
        assert candidate["sources"][0]["current_title"] and candidate["submission"] == "pending"
        assert candidate["release"] is None
        published_body=packet["body"]
        print("policy",published_body,flush=True)
        assert not packet["raw"] and not packet["project_wiki"]
        published=skill_market.decide(packet["id"],"admin",SimpleNamespace(approve=True,reason="测试审核",digest=packet["reviewed_digest"]))
        assert published["number"]==i+1
        created = client.get(path).json()["skills"]["created"][0]
        assert created["submission"] == "published" and created["release"]["available"]
        assert created["release"]["version_id"] == published["version_id"]
        assert not created["release"]["feedback"]["tasks"]
        releases.append((path, published["version_id"]))
        print("published",i+1,packet["report"]["after"],flush=True)
    for n,(path,vid) in enumerate(releases):
        release = client.get(path).json()["skills"]["created"][0]["release"]
        assert release["version_id"] == vid and release["current"] == (n == 1)
        assert release["feedback"]["tasks"] == 1
        assert set(release["feedback"]) == {"tasks", "passed", "failed"}
    print("PASS two projects, dual evidence, independent verification, release and fresh workspace")
    return client, releases


if __name__=="__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        check(Path(folder),"--live" in sys.argv)
