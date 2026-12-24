"""Run a two-task Wiki maintenance session in a disposable project."""
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import team, add_user
from fastapi.testclient import TestClient
import project_knowledge as pk
import task_digest as td

os.environ["EMBEDDING_PROVIDER"] = "fake"
with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    client = TestClient(team(Path(folder)))
    password = uuid4().hex
    add_user("alice", password=password)
    token = client.post("/auth/login", json=dict(username="alice", password=password, label="web")).json()["token"]
    client.headers.update({"Authorization": "Bearer " + token})

    pid=pk.create_project("主题库","alice",protected=True)["project"]["id"]
    def start():
        tid=pk.create_task(pid,"打印器")["id"]
        ref=pk.add_raw_source(pid,"human_document","本轮源码",task_id=tid)["id"]
        pk.complete_task(tid,"partial")
        session=str(uuid4())
        def call(action,**args):
            response = client.post(f"/projects/{pid}/improvements/{tid}/maintenance",
                                   json=dict(role="wiki",session=session,action=action,data=args))
            assert response.status_code == 200, response.text
            return response.json()
        call("begin",consent=True)
        call("overview")
        call("read_raw")
        return tid,ref,call
    tid,ref,call=start()
    def approve(changes):
        preview=call("submit",changes=changes)["result"]
        return td.decide(pid,tid,preview["id"],"alice",True)
    changes=[dict(op="create",wiki_type=t,title=name,body=text,reason="同一材料的两个视角",source_refs=[ref])
             for t,name,text in [("concept","分派","见 [[语法|目标语言]]。"),("comparison","语法","Python 与 Mathematica，示例 `[[分派]]`")]]
    first,second=approve(changes)["pages"]
    a,b=first["page_id"],second["page_id"]
    assert pk.get_wiki_page(a)["wiki_type"]=="concept"
    assert [(n["page_id"], n["direction"]) for n in pk.page_neighbors(pid,b,direction="both")] == [(a,"in")]
    tid,ref2,call=start()
    assert call("follow",id=b)["data"]["incoming"]==[dict(id=a,kind="related")]
    call("read_page",id=a)
    approve([dict(op="update",page_id=a,base_revision=0,rewrite=True,body="按表达式类型分派，再按 [[语法]] 输出。",
                  reason="合并两个来源",source_refs=[ref2])])
    page=pk.get_wiki_page(a)
    assert page["source_refs"]==[ref,ref2] and page["revision"]==1 and page["wiki_type"]=="concept"
    print("PASS Wiki growth, backlinks and revision evidence")
