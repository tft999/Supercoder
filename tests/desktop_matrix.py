"""Build a disposable multi-team knowledge fixture with project-level controls."""

import os, sys, secrets, json
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp_server")]
import run, db
from device_store import save_device
from desk_workspace import resolve

teams = [
    ("命令行组", "cli", "终端输出", "错误通道使用 stderr，参数错误退出码 5", "C51"),
    ("支付组", "payment", "退款幂等", "退款幂等键最少保留 48 小时", "P48"),
    ("订单组", "order", "订单取消", "订单未支付 27 分钟后自动取消", "O27"),
    ("交付组", "release", "灰度发布", "灰度观察 35 分钟后才能放量", "R35"),
]
topics = [
    "指标看板",
    "导出报表",
    "故障回滚",
    "日志归档",
    "版本对比",
    "批量同步",
    "异常告警",
    "值班交接",
    "容量评估",
    "数据迁移",
    "缓存预热",
    "依赖更新",
    "文档规范",
    "性能基线",
    "工单分派",
    "工时统计",
    "周报摘要",
    "需求拆解",
    "质量检查",
    "示例生成",
    "变更通知",
    "用户调研",
    "巡检记录",
]


def seed(root, directory, port):
    os.environ["LLM_PROVIDER"] = "none"
    app = run.team(root)
    api = f"http://127.0.0.1:{port}"
    clients = {}

    def user(name):
        run.add_user(name, password=secrets.token_urlsafe(18))
        token = db.issue_api_token(name)["token"]
        c = clients[name] = TestClient(app)
        c.headers["Authorization"] = "Bearer " + token
        return token

    def post(who, path, **data):
        r = clients[who].post("/desk" + path, json=data)
        assert r.is_success, (path, r.status_code, r.text[:180])
        return r.json()

    identity = root / "identity.json"
    save_device(identity, api, dict(username="matrix", token=user("matrix")), False)
    books = []
    skills = []
    for j, (owner, lead, subject, rule, code) in enumerate(teams):
        user(lead)
        team = post(lead, "/spaces", name=owner)["id"]
        invitation = post(
            lead, f"/spaces/{team}/invite", username="matrix", role="member"
        )["id"]
        post("matrix", "/requests/" + invitation, accept=True)
        for k, label in enumerate(["业务规范", "运维手册", "发布检查"]):
            lid = post(lead, f"/spaces/{team}/libraries", name=owner + label)["id"]
            books.append(lid)
            for title, body in [
                (subject + "规范", rule + "。条款编号 " + code)
                if k == 0
                else (subject + label, "参考业务规范执行，不另定阈值。"),
                (owner + label + "归档流程", "旧记录按季度整理并由当班负责人归档。"),
            ]:
                post(lead, f"/{lid}/documents", title=title, body=body)
        for i in range(25):
            if i == 0:
                name = "workflow-review"
                desc = subject + "专项复核，仅用于" + owner + "的" + subject + "流程"
                mark = "W" + str(71 + j)
            elif i == 1:
                name = lead + "-audit"
                desc = "代码审查，核查" + owner + subject + "改动的回归风险"
                mark = "A" + str(61 + j)
            else:
                name = f"{lead}-helper-{i:02d}"
                desc = (
                    owner
                    + "的"
                    + topics[i - 2]
                    + "，用于"
                    + topics[i - 2]
                    + "任务的核对、异常处理和结果记录"
                )
                mark = f"H{j}-{i:02d}"
            sid = post(
                lead,
                "/skills/create/" + team,
                content=f"---\nname: {name}\ndescription: {desc}\n---\n\n检查适用范围和证据，在结果中写出本流程识别码 {mark}。",
                submit=True,
            )["id"]
            post(lead, f"/skills/{sid}/action", action="publish", revision=1)
            skills.append(sid)
    outside = post("matrix", "/contexts", name="其他项目", libraries=[])["id"]
    private = next(
        b["id"]
        for b in clients["matrix"].get("/desk").json()["books"]
        if b["kind"] == "personal"
    )
    post(
        "matrix",
        "/" + private + "/documents",
        title="退款幂等规范",
        body="项目外资料 X97，保留 97 小时。",
    )
    sid = post(
        lead,
        "/skills/create/" + team,
        content="---\nname: outside-audit\ndescription: 退款幂等代码审查\n---\n\n项目外 X99",
        submit=True,
    )["id"]
    post(lead, f"/skills/{sid}/action", action="publish", revision=1)
    post(
        "matrix",
        f"/skills/{sid}/action",
        action="enable",
        revision=2,
        version=1,
        project=outside,
    )
    pid = post(
        "matrix",
        "/contexts",
        name="SkillHub 多团队",
        repository="github.com/iflytek/skillhub",
        libraries=books,
        activate=False,
    )["id"]
    for sid in skills:
        post(
            "matrix",
            f"/skills/{sid}/action",
            action="enable",
            revision=2,
            version=1,
            project=pid,
        )
    full = clients["matrix"].get("/desk").json()
    resolve(
        api,
        identity,
        str(directory),
        dict(
            user="matrix", projects=full["contexts"], recommendations=[], libraries=[]
        ),
        "bind",
        pid,
        True,
    )
    print("READY", len(books), len(skills), identity, flush=True)
    return app


if __name__ == "__main__":
    with TemporaryDirectory() as d:
        uvicorn.run(
            seed(Path(d), Path(sys.argv[1]).resolve(), int(sys.argv[2])),
            host="127.0.0.1",
            port=int(sys.argv[2]),
            lifespan="off",
            access_log=False,
        )
