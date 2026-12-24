"""Disposable demo. Only --cloud enables SiliconFlow for the sample engineering library."""

import os
import argparse
import json
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run


def seed(app, cloud=False):
    clients = {}
    for name in ("lead", "dev"):
        password = secrets.token_urlsafe(10)
        run.add_user(name, password=password)
        c = clients[name] = TestClient(app)
        token = c.post(
            "/auth/login", json=dict(username=name, password=password)
        ).json()["token"]
        c.headers["Authorization"] = "Bearer " + token
        print(f"{name}  {password}", flush=True)

    password = secrets.token_urlsafe(10)
    run.add_user("market", role="admin", password=password)
    reviewer = TestClient(app)
    token = reviewer.post(
        "/auth/login", json=dict(username="market", password=password)
    ).json()["token"]
    reviewer.headers["Authorization"] = "Bearer " + token
    print(f"market  {password}", flush=True)

    def approve(result):
        reviewer.post(
            "/desk/market/review/" + result["review"],
            json=dict(action="approve", comment="已核对公开范围"),
        ).raise_for_status()

    def post(path, who="lead", **data):
        r = clients[who].post("/desk" + path, json=data)
        r.raise_for_status()
        return r.json()

    def invite(space, name, role, who):
        r = post("/spaces/" + space + "/invite", who, username=name, role=role)
        post("/requests/" + r["id"], name, accept=True)

    engineering = post("/spaces", name="平台研发组")["id"]
    payment = post("/spaces", "dev", name="支付项目")["id"]
    invite(engineering, "dev", "member", "lead")
    invite(payment, "lead", "viewer", "dev")

    def skill(name, description, instructions, who="lead", published=True):
        text = f"---\nname: {name}\ndescription: {description}\n---\n\n{instructions}"
        sid = post("/skills/create/" + engineering, who, content=text, submit=True)[
            "id"
        ]
        if published:
            post(
                "/skills/" + sid + "/action",
                action="publish",
                revision=1,
                release="首个团队版",
            )
        return sid

    vehicle = post("/spaces", name="CAN 信号解析")["id"]
    invite(vehicle, "dev", "member", "lead")
    dbc = post("/spaces/" + vehicle + "/libraries", name="车载信号验证规范")["id"]
    example = post(
        "/" + dbc + "/documents",
        title="车速信号验证用例",
        body="演示信号 VehicleSpeed 量程 0 至 250 km/h，分辨率 0.1 km/h。验证零值、上下边界、越界和无效值。",
    )
    post(
        "/spaces/" + vehicle + "/recommend",
        repository="git.example.com/vehicle/can-parser",
        libraries=[dbc],
    )

    def publish_config(kind, name, description, **fields):
        config = dict(
            name=name,
            description=description,
            tags=["CAN", "DBC"],
            phases=["开发", "验证"],
            **fields,
        )
        sid = post(
            "/skills/create/" + vehicle,
            "dev",
            kind=kind,
            submit=True,
            content=json.dumps(config, ensure_ascii=False, indent=2),
        )["id"]
        url = "/skills/" + sid + "/action"
        post(url, action="publish", revision=1)
        approve(post(url, action="list", revision=2))
        return sid

    prompt = publish_config(
        "prompt",
        "CAN 信号边界检查",
        "按信号量程生成边界测试用例",
        template="请为 {{signal}} 生成边界测试表，物理范围为 {{range}}。列出输入、期望结果和依据。",
    )
    mcp = publish_config(
        "mcp",
        "DBC 信号目录",
        "查询授权目录中的信号定义与缩放系数",
        transport="stdio",
        tools=["list_signals", "read_signal"],
        permissions="仅读取指定 DBC 目录，不访问车辆或总线",
        env=["DBC_ROOT"],
    )
    assistant = publish_config(
        "agent",
        "车载信号测试助手",
        "整理 DBC 信号定义和测试建议",
        role="车载通信测试工程师",
        instructions="核对量程与缩放系数，输出边界用例。资料不足时标记待确认项。",
        references=[prompt, mcp],
    )
    post("/skills/" + prompt + "/action", "dev", action="enable", revision=3, version=1)

    post(
        "/spaces/" + vehicle + "/ipd",
        revision=0,
        manager="dev",
        phase="开发",
        status="进行中",
        stack="C++ · CAN · DBC",
        goal="完成车速信号解析与边界验证",
        repositories=["git.example.com/vehicle/can-parser"],
        note="通过方案评审",
    )
    post(
        "/spaces/" + vehicle + "/ipd",
        "dev",
        revision=1,
        manager="dev",
        phase="验证",
        status="进行中",
        stack="C++ · CAN · DBC",
        goal="完成车速信号解析与边界验证",
        repositories=["git.example.com/vehicle/can-parser"],
        note="开发自测通过，开始验证信号边界",
    )
    post("/spaces/" + vehicle + "/ipd/picks", revision=2, resources=[dbc])
    post(
        "/quality",
        "dev",
        kind="doc",
        resource=example["id"],
        version=1,
        category="used",
    )
    post(
        "/spaces/" + vehicle + "/review",
        "dev",
        action="save",
        revision=3,
        number=1,
        edit=0,
        review=dict(
            outcome="已完成车速信号解析与边界用例设计，待实车联调。",
            lessons="先核对 DBC 字节序和缩放系数，再覆盖零值、上下界、越界及无效值。",
            followup="验证负责人在发布前补齐实车回放记录。",
            items=[dict(id=example["id"], version=1)],
        ),
    )
    environment = post(
        "/spaces/" + vehicle + "/work-environment",
        "dev",
        revision=3,
        repository="git.example.com/vehicle/can-parser",
    )

    post(
        "/assistants/space/" + vehicle,
        action="recommend",
        phase="验证",
        resource=assistant,
        version=1,
    )
    post(
        "/skills/" + assistant + "/action",
        "dev",
        action="enable",
        revision=3,
        version=1,
        project=environment["id"],
    )
    post(
        "/assistants/space/" + vehicle,
        action="wiki",
        resource="wiki",
        version=1,
        extra="保留信号量程、字节序和缩放系数，并逐条标注依据。",
    )
    style = skill(
        "coding-standards",
        "编码规范 · 变量命名约定、缩进和注释格式",
        "检查函数命名和注释是否明确，按团队格式化配置核对缩进，并标注文件位置。",
    )
    approve(post("/skills/" + style + "/action", action="list", revision=2))
    post("/assistants/space/" + vehicle, action="reference", resource=style, version=1)
    review = skill(
        "review-changes",
        "代码审查 · 检查变更风险与测试覆盖",
        "## 审查流程\n1. 阅读变更范围和相关测试。\n2. 按影响程度列出潜在回归并附文件位置。\n3. 标出未验证的假设和建议补充的测试。",
    )
    approve(post("/skills/" + review + "/action", action="list", revision=2))
    post("/skills/" + review + "/action", "dev", action="enable", revision=3, version=1)
    draft = clients["dev"].get("/desk/skills", params=dict(sid=review)).json()
    post(
        "/skills/" + review + "/draft",
        "dev",
        revision=3,
        submit=True,
        content=draft["content"] + "\n4. 核对异常分支和回滚方案。",
        summary="增加回滚检查与审查模板",
        files={"templates/review.md": "## 风险与位置\n\n## 回滚方案\n\n## 验证结果"},
    )
    post(
        "/skills/" + review + "/action",
        action="publish",
        revision=4,
        release="增加回滚检查与审查模板",
    )
    skill(
        "release-notes",
        "发布说明 · 整理功能变更和升级注意事项",
        "按新增、修复、兼容性变化分组。仅写可验证的改动。",
    )
    skill(
        "incident-summary",
        "故障复盘 · 整理时间线和后续行动",
        "记录影响范围、时间线、已验证的根因和跟进事项。移除个人信息。",
        "dev",
        False,
    )
    rules = post(
        "/spaces/" + engineering + "/libraries",
        name="后端开发规范",
        options=dict(
            description="退款接口、幂等性和线上故障复盘",
            strategy="hybrid",
            embedding_model="BAAI/bge-m3" if cloud else "local",
            automation="review" if cloud else "off",
            rerank=cloud,
            focus=["技术概念", "实践经验"],
        ),
    )["id"]
    faq = post(
        "/spaces/" + engineering + "/libraries",
        name="研发服务台",
        options=dict(category="faq", description="常见问题与标准答复"),
    )["id"]
    post(
        "/" + faq + "/documents",
        title="怎样申请测试环境？",
        body="在内部工单系统选择测试环境，填写项目、用途和到期时间。",
        faq=True,
        aliases=["如何开通测试环境", "测试环境申请"],
        exclude=["如何申请生产环境"],
        tags=["环境管理"],
    )
    biz = post("/spaces/" + payment + "/libraries", "dev", name="支付业务手册")["id"]
    post("/" + rules + "/share", team="支付项目", enabled=True)
    post(
        "/" + rules + "/policy",
        prompt="按故障现象、适用条件、修复步骤和例外整理主题。引用原始文档，保留不同系统间的差异。",
    )
    a = post(
        "/" + rules + "/documents",
        title="退款接口设计规范",
        tags=["接口", "幂等"],
        folder="研发规范",
        body="每笔退款请求必须携带幂等键。同一笔业务的重试应返回首次处理结果。",
    )["id"]
    b = post(
        "/" + rules + "/documents",
        "dev",
        title="支付超时复盘",
        tags=["事故", "超时"],
        folder="故障复盘",
        body="客户端超时后更换了幂等键，导致退款重复提交。重试必须复用原键。",
    )["id"]
    topic = post(
        "/" + rules + "/pages",
        title="退款幂等性",
        refs=[a, b],
        body="## 适用规则\n每笔退款使用唯一幂等键，重试时复用原键。[1]\n\n## 故障案例\n超时后更换幂等键会导致重复提交。[2]",
    )
    post(
        "/" + rules + "/revise/" + a,
        version=1,
        body="每笔退款请求必须携带幂等键。同一笔业务的重试应返回首次处理结果。幂等键至少保留 48 小时。",
    )
    post(
        "/quality",
        "dev",
        kind="wiki",
        resource=topic["id"],
        version=1,
        category="error",
        note="原规范已新增幂等键保留时长，Wiki 还未说明。",
    )
    post("/quality", "dev", kind="skill", resource=review, version=1, category="used")
    post(
        "/" + biz + "/documents",
        "dev",
        title="退款审批流程",
        body="人工复核通过后发起退款。超时先核实处理状态，再按接口规范重试。",
    )
    for lib, who, title, description, tags, example in [
        (
            rules,
            "lead",
            "后端开发规范",
            "服务端接入与联调时，核对幂等设计和异常处理约定。",
            "后端 接口",
            "请求超时后如何安全重试？",
        ),
        (
            faq,
            "lead",
            "研发服务台",
            "面向新同事的研发环境与常用流程问答。",
            "入职 环境",
            "测试环境如何申请？",
        ),
        (
            biz,
            "dev",
            "支付业务手册",
            "帮助订单和售后团队了解退款流程与人工审核要求。",
            "支付 退款",
            "退款什么时候进入复核？",
        ),
    ]:
        approve(
            post(
                "/catalog/publish/" + lib,
                who,
                title=title,
                description=description,
                tags=tags,
                example=example,
                revision=0,
            )
        )
    post("/skills/" + review + "/action", action="list", revision=5)
    post(
        "/catalog/publish/" + biz,
        "dev",
        title="支付业务手册",
        description="供订单与售后团队查阅退款复核条件和异常处理流程。",
        tags="支付 退款 售后",
        example="退款复核失败后怎么办？",
        revision=1,
    )
    repo = "git.example.com/platform/payment-service"
    post(
        "/spaces/" + engineering + "/recommend", repository=repo, libraries=[rules, faq]
    )
    for user, c in clients.items():
        project = post(
            "/contexts",
            user,
            name="支付系统开发",
            description="退款接口、幂等设计与支付流程",
            repository=repo,
            libraries=[rules, biz],
        )["id"]
        if user == "dev":
            post(
                "/skills/" + review + "/action",
                "dev",
                action="scope",
                revision=5,
                version=1,
                project=project,
            )
        post(
            "/contexts",
            user,
            name="订单服务",
            repository="git.example.com/platform/order-service",
            description="订单履约与退款联调",
            libraries=[rules, faq],
            activate=False,
        )
        post(
            "/outputs",
            user,
            project_id=project,
            name="支付超时排查清单.md",
            task="支付系统上线检查",
            body="# 排查清单\n\n1. 核对交易流水\n2. 确认幂等键",
        )
        post(
            "/outputs",
            user,
            project_id=project,
            name="支付超时排查清单.md",
            task="支付系统上线检查",
            body="# 排查清单\n\n1. 核对交易流水\n2. 确认幂等键\n3. 确认对账状态",
        )
        private = next(
            b["id"] for b in c.get("/desk").json()["books"] if b["kind"] == "personal"
        )
        post(
            "/" + private + "/documents",
            user,
            title="个人排查笔记",
            body="退款超时排查经验：先查请求流水，再比对幂等键。整理后可贡献给项目。",
        )

    # An independent consumer can discover the listings without source membership.
    password = secrets.token_urlsafe(10)
    run.add_user("order", password=password)
    clients["order"] = TestClient(app)
    login = (
        clients["order"]
        .post("/auth/login", json=dict(username="order", password=password))
        .json()
    )
    clients["order"].headers["Authorization"] = "Bearer " + login["token"]
    print(f"order  {password}", flush=True)
    orders = post("/spaces", "order", name="订单团队")["id"]
    invite(orders, "dev", "member", "order")
    post(
        "/contexts",
        "order",
        name="订单服务",
        repository="git.example.com/platform/order-service",
        libraries=[],
    )


def seed_lab(app):
    """Add the fifth-round offline desktop acceptance scenario."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    import space_lab_flow

    for name in ("reader", "admin"):
        password = secrets.token_urlsafe(12)
        run.add_user(
            name, role="admin" if name == "admin" else "user", password=password
        )
        print(f"{name}  {password}", flush=True)
    client = TestClient(app)
    auth = {u: run.db.issue_api_token(u)["token"] for u in ("lead", "dev", "reader")}

    def call(u, path, body=None):
        r = client.request(
            "GET" if body is None else "POST",
            "/desk" + path,
            json=body,
            headers={"Authorization": "Bearer " + auth[u]},
        )
        assert r.is_success, (path, r.status_code, r.text[:150])
        return r.json()

    team = call("lead", "/spaces", dict(name="智能演化验收组"))["id"]
    base = "/spaces/" + team
    for u, role in [("dev", "member"), ("reader", "viewer")]:
        req = call("lead", base + "/invite", dict(username=u, role=role))
        call(u, "/requests/" + req["id"], dict(accept=True))
    url = base + "/evolution"
    space_lab_flow.releases(call, url)
    pid, tasks = space_lab_flow.seed()
    os.environ.update(
        LLM_PROVIDER="fake",
        LLM_FAKE_RESPONSE=json.dumps(
            dict(
                name="cache-refresh",
                description="多节点缓存过期后，用于核对失效时间并安全刷新缓存。",
                prerequisites=["确认缓存键、节点范围和回退方案"],
                steps=[
                    dict(
                        text="逐节点读取缓存版本和失效时间，标记过期节点。",
                        refs=["E1", "E2"],
                    ),
                    dict(
                        text="仅刷新过期节点并复核时间戳，确认所有节点版本一致。",
                        refs=["E1", "E2"],
                    ),
                ],
                limits=[],
                fallback="发现版本冲突时停止刷新，保留现场并回退至上一个一致版本。",
                checks=[
                    "准备两个版本一致的节点和一个过期节点，刷新后验证三个节点的版本一致。",
                    "模拟节点离线，确认流程停止并保留原缓存。",
                ],
            )
        ),
    )
    call("lead", url + "/settings", dict(revision=0, atoms=True, quality=True))
    call("lead", url + "/sources", dict(revision=1, project=pid, enabled=True))
    call(
        "lead",
        url + "/model",
        dict(revision=2, provider=call("lead", url)["model"]["provider"]["key"]),
    )
    grant = call("lead", url)["model"]["grant"]
    for i, u in enumerate(("lead", "dev")):
        p = call(u, url + "/tasks/" + tasks[i])
        call(
            u,
            url + "/contribute",
            dict(
                revision=3 + i,
                task=tasks[i],
                snapshot=p["snapshot"],
                model_grant=grant,
                segments=[
                    dict(
                        start=1,
                        end=4,
                        topic="多节点缓存刷新",
                        method="核对节点失效时间，刷新过期缓存并复核版本",
                        condition="多节点缓存",
                    )
                ],
            ),
        )
    key = call("lead", url)["groups"][0]["key"]
    p = call("lead", url + "/draft/preview", dict(key=key))
    call(
        "lead",
        url + "/draft/generate",
        dict(
            key=key, revision=p["revision"], previous="", fingerprint=p["fingerprint"]
        ),
    )
    return team


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8037)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cloud", action="store_true")
    mode.add_argument(
        "--lab",
        action="store_true",
        help="Seed local Skill distillation with a fixed model response",
    )
    args = parser.parse_args()
    os.environ["LLM_PROVIDER"] = "none"
    with TemporaryDirectory() as tmp:
        if args.lab:
            os.environ.update(
                EMBEDDING_PROVIDER="fake",
                SKILL_EMBEDDING_PROVIDER="fake",
                EMBEDDING_CACHE_PATH=str(Path(tmp) / "vectors.db"),
                STAGE_CONSOLIDATION_AUTO="0",
            )
        app = run.team(Path(tmp))
        import threading
        import library_maintenance

        import resource_discovery

        resource_discovery.warmup()
        seed(app, args.cloud)
        if args.lab:
            team = seed_lab(app)
            print(
                f"Offline fixture (fixed response) http://127.0.0.1:{args.port}/#space/{team}/evolution",
                flush=True,
            )
            uvicorn.run(
                app, host="127.0.0.1", port=args.port, lifespan="off", access_log=False
            )
            sys.exit(0)
        stop = threading.Event()
        workers = library_maintenance.start(stop)
        try:
            uvicorn.run(
                app, host="127.0.0.1", port=args.port, lifespan="off", access_log=False
            )
        finally:
            stop.set()
            for thread in workers:
                thread.join(timeout=70)
