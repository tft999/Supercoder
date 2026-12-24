"""Versioned shared-space test cases. Text evaluations and manual observations stay separate from release decisions."""

import json
import time

from typing import Literal

from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field

import db
import llm
from library import Input, User, require, rows
from project_knowledge import _new_id
import quality_center
import team_skills
import skill_assessment
import skill_trials

router = APIRouter(prefix="/desk/spaces/{team}/datasets")

WORD = {
    "join_runs": (
        "跨文本片段的 Dear {{NAME}}!，姓名加粗，感叹号斜体",
        "Dear Lin!，保留姓名加粗和感叹号斜体",
    ),
    "replace_all": ("{{NAME}} / {{NAME}}", "Lin / Lin"),
    "nested_tables": ("嵌套表格中的 {{NAME}}", "内层单元格为 Lin"),
    "headers_footers": ("页眉与页脚分别含 {{NAME}}", "页眉和页脚均为 Lin"),
    "keep_enabled": ("启用搬迁支持，条款包含 Grant 7200", "保留条款，移除条件标记"),
    "drop_disabled": (
        "关闭搬迁支持，条款包含 Grant 7200",
        "移除整段条款，仅保留 Offer 和 Regards",
    ),
    "drop_heading": ("关闭搬迁支持，含独立标题 Moving support", "移除标题和条款段落"),
    "audit_markers": (
        "Offer for {{NAME}} 与 Offer for Lin",
        "检出未替换标记，放行已填写文本",
    ),
    "audit_values": (
        "Offer for 后缺少姓名，与 Offer for Lin 对照",
        "识别必填字段缺失，放行已填写文本",
    ),
    "audit_units": ("Office 01423 与附加 14 days 的文本", "保留编号，识别天数泄漏"),
}


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS skill_datasets(
      id TEXT NOT NULL, revision INTEGER NOT NULL, team TEXT NOT NULL, name TEXT NOT NULL,
      description TEXT NOT NULL, cases TEXT NOT NULL, skills TEXT NOT NULL,
      actor TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(id,revision));
    CREATE INDEX IF NOT EXISTS skill_datasets_team ON skill_datasets(team,id,revision);
    CREATE TABLE IF NOT EXISTS harness_samples(
      dataset TEXT NOT NULL,revision INTEGER NOT NULL,skill TEXT NOT NULL,
      version INTEGER NOT NULL,turn_ref TEXT NOT NULL,PRIMARY KEY(dataset,revision));
    CREATE TABLE IF NOT EXISTS dataset_observations(
      id TEXT PRIMARY KEY, dataset TEXT NOT NULL, revision INTEGER NOT NULL,
      skill TEXT NOT NULL, version INTEGER NOT NULL, digest TEXT NOT NULL,
      outputs TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL,
      FOREIGN KEY(dataset,revision) REFERENCES skill_datasets(id,revision));
    CREATE TABLE IF NOT EXISTS dataset_batches(
      id TEXT PRIMARY KEY, dataset TEXT NOT NULL, revision INTEGER NOT NULL,
      skill TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL,
      engine TEXT NOT NULL, targets TEXT NOT NULL, status TEXT NOT NULL,
      updated REAL NOT NULL, results TEXT NOT NULL,
      FOREIGN KEY(dataset,revision) REFERENCES skill_datasets(id,revision));
    CREATE INDEX IF NOT EXISTS dataset_batch_lookup ON dataset_batches(dataset,revision,skill);
    CREATE INDEX IF NOT EXISTS dataset_runs ON dataset_observations(dataset,revision);
    """)


class Case(BaseModel, extra="forbid"):
    name: str = Field(min_length=1, max_length=100)
    split: Literal["fixed", "holdout"] = "fixed"
    input: str = Field(min_length=1, max_length=5000)
    expected: str = Field(min_length=1, max_length=5000)
    rule: Literal["equals", "contains"] = "equals"


class Dataset(Input, extra="forbid"):
    id: str = ""
    revision: int = Field(default=0, ge=0)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    skills: list[str] = Field(default_factory=list, max_length=50)
    cases: list[Case] = Field(min_length=1, max_length=100)


class Observation(BaseModel, extra="forbid"):
    revision: int = Field(gt=0)
    skill: str
    version: int = Field(gt=0)
    digest: str
    outputs: list[str] = Field(min_length=1, max_length=100)


def available(c, team):
    return {
        r["id"]: dict(r)
        for r in c.execute(
            """
        SELECT id,name,version,resource_id FROM policy_releases
        WHERE team=? AND version=current AND kind='skill' ORDER BY name""",
            (team,),
        )
    }


def latest(c, team):
    return c.execute(
        """SELECT d.* FROM skill_datasets d JOIN (
        SELECT id,max(revision) revision FROM skill_datasets WHERE team=? GROUP BY id
        ) x USING(id,revision) WHERE d.team=? ORDER BY d.rowid DESC""",
        (team, team),
    )


def describe(row, skills):
    cases = json.loads(row["cases"])
    fixed = sum(case["split"] == "fixed" for case in cases)
    return dict(
        id=row["id"],
        revision=row["revision"],
        name=row["name"],
        description=row["description"],
        actor=row["actor"],
        created=row["created"],
        kind="team",
        fixed=fixed,
        holdout=len(cases) - fixed,
        skills=[s for s in json.loads(row["skills"]) if s in skills],
    )


def external(c, skill, details=False):
    row = c.execute(
        "SELECT content,files FROM desk_skill_versions WHERE skill=? AND version=?",
        (skill["id"], skill["version"]),
    ).fetchone()
    files = {**json.loads(row["files"] or "{}"), "SKILL.md": row["content"]}
    suite = skill_trials.configured(skill["resource_id"], skill["name"], files)
    if not suite:
        return None
    builtin = suite.evaluator == "offer_check:evaluate" and suite.public_fixed
    data = dict(
        id="system_" + skill["id"],
        name=(
            "录用函 · Word 文档处理"
            if builtin
            else skill["name"] + " · " + suite.version
        ),
        kind="system",
        revision=suite.version,
        skills=[skill["id"]],
        fixed=len(suite.fixed),
        holdout=len(suite.holdout),
        description=suite.environment + " · " + suite.model,
        actor="服务端",
        cases=[],
    )
    if details and suite.public_fixed:
        for name in suite.fixed:
            sample = None
            if builtin:
                import offer_check

                sample = WORD.get(offer_check.CASES.get(name))
            data["cases"].append(
                dict(
                    name=name,
                    split="fixed",
                    rule="verifier",
                    input=sample[0] if sample else "由验证器提供",
                    expected=sample[1] if sample else "由验证器判定",
                )
            )
    return data


@router.get("")
def catalog(team: str, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        lead = quality_center.access(c, team, user)
        skills = available(c, team)
        items = [describe(r, skills) for r in latest(c, team)]
        warning = False
        for skill in skills.values():
            try:
                system = external(c, skill)
            except HTTPException as exc:
                if exc.status_code != 422:
                    raise
                warning = True
                continue
            if system:
                items.append(system)
        return dict(
            lead=lead, items=items, skills=list(skills.values()), warning=warning
        )


def find(c, team, key, revision=0):
    return require(
        c.execute(
            """SELECT * FROM skill_datasets
        WHERE team=? AND id=? AND (?=0 OR revision=?) ORDER BY revision DESC LIMIT 1""",
            (team, key, revision, revision),
        ).fetchone(),
        "评测集或版本不存在",
        404,
    )


def grade(cases, outputs):
    return [
        case["expected"] == actual
        if case["rule"] == "equals"
        else case["expected"] in actual
        for case, actual in zip(cases, outputs, strict=True)
    ]


@router.get("/{key}")
def read(team: str, key: str, revision: int = 0, user=User):
    with db._cursor() as c:
        c.execute("BEGIN")
        lead = quality_center.access(c, team, user)
        skills = available(c, team)
        if key.startswith("system_"):
            skill = require(skills.get(key[7:]), "关联资源不可用", 404)
            return require(external(c, skill, True), "评测配置已变化", 404)
        row = find(c, team, key, revision)
        data = describe(row, skills)
        cases = json.loads(row["cases"])
        data["cases"] = [case for case in cases if lead or case["split"] == "fixed"]
        data["versions"] = rows(
            c,
            "SELECT revision,actor,created FROM skill_datasets WHERE team=? AND id=? ORDER BY revision DESC",
            team,
            key,
        )
        data["runs"] = []
        data["targets"] = []
        if lead:
            for sid in data["skills"]:
                number = skills[sid]["version"]
                profile, _ = skill_assessment.package(c, sid, number, user)
                data["targets"].append(
                    dict(skill=sid, version=number, digest=profile["digest"])
                )
            for run in c.execute(
                """SELECT * FROM dataset_observations WHERE dataset=? AND revision=?
                ORDER BY rowid DESC LIMIT 10""",
                (key, row["revision"]),
            ):
                if run["skill"] in skills:
                    outputs = json.loads(run["outputs"])
                    data["runs"].append(
                        dict(dict(run), outputs=outputs, passed=grade(cases, outputs))
                    )
        return data


@router.post("")
def save(team: str, body: Dataset, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        return save_revision(c, team, body, user)


def save_revision(c, team, body, user):
    require(quality_center.access(c, team, user))
    if body.id:
        old = find(c, team, body.id)
        require(old["revision"] == body.revision, "评测集已更新，请重新打开后编辑", 409)
    else:
        require(body.revision == 0, "新评测集不得指定已有版本", 422)
    require(
        all(
            r["name"].casefold() != body.name.casefold() or r["id"] == body.id
            for r in latest(c, team)
        ),
        "空间中已有同名评测集",
        409,
    )
    skills = available(c, team)
    require(
        len(set(body.skills)) == len(body.skills)
        and all(s in skills for s in body.skills),
        "只能关联本空间可用的已发布 Skill",
        422,
    )
    cases = [case.model_dump() for case in body.cases]
    require(any(x["split"] == "fixed" for x in cases), "至少保留一个固定用例", 422)
    for case in cases:
        case["name"] = case["name"].strip()
        require(
            case["name"] and case["input"].strip() and case["expected"].strip(),
            "请填写用例名称、输入和预期输出",
            422,
        )
    for field in ("name", "input"):
        require(
            len({x[field].strip().casefold() for x in cases}) == len(cases),
            "用例名称或输入重复，请检查固定集和留出集",
            422,
        )
    key = body.id or _new_id("dataset")
    c.execute(
        "INSERT INTO skill_datasets VALUES(?,?,?,?,?,?,?,?,?)",
        (
            key,
            body.revision + 1,
            team,
            body.name,
            body.description,
            json.dumps(cases, ensure_ascii=False),
            json.dumps(body.skills),
            user,
            db._now(),
        ),
    )
    return dict(id=key, revision=body.revision + 1)


@router.post("/{key}/observations")
def observe(team: str, key: str, body: Observation, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        require(quality_center.access(c, team, user))
        row = find(c, team, key)
        require(row["revision"] == body.revision, "评测集已更新，请重新打开", 409)
        require(
            body.skill in json.loads(row["skills"])
            and body.skill in available(c, team),
            "关联已失效",
            409,
        )
        skill = team_skills.lookup(c, body.skill)
        profile, _ = skill_assessment.package(c, body.skill, body.version, user)
        require(
            skill["current"] == body.version and body.digest == profile["digest"],
            "Skill 版本已变化，请刷新",
            409,
        )
        cases = json.loads(row["cases"])
        require(
            len(body.outputs) == len(cases)
            and all(0 < len(s) <= 5000 for s in body.outputs),
            "请为每个用例录入实际输出，最多 5000 字符",
            422,
        )
        key_run = _new_id("observation")
        c.execute(
            "INSERT INTO dataset_observations VALUES(?,?,?,?,?,?,?,?,?)",
            (
                key_run,
                key,
                body.revision,
                body.skill,
                body.version,
                body.digest,
                json.dumps(body.outputs, ensure_ascii=False),
                user,
                db._now(),
            ),
        )
        return dict(id=key_run, passed=grade(cases, body.outputs))


class Version(BaseModel, extra="forbid"):
    version: int = Field(gt=0)
    digest: str


class Batch(BaseModel, extra="forbid"):
    revision: int = Field(gt=0)
    skill: str
    targets: list[Version] = Field(min_length=1, max_length=2)
    engine: str


def engine():
    try:
        client = llm.get_llm()
    except llm.LLMError:
        return None, ""
    if not client:
        return None, ""
    label = "离线模拟" if client.name == "fake" else client.name + " / " + client.model
    return client, label


def batch_scope(c, team, key, revision, skill, user):
    require(quality_center.access(c, team, user))
    row = find(c, team, key, revision)
    require(
        skill in json.loads(row["skills"]) and skill in available(c, team),
        "关联已失效",
        409,
    )
    return row


def expire_batches(c, key):
    c.execute(
        """UPDATE dataset_batches SET status='interrupted'
                 WHERE dataset=? AND status='running' AND updated<?""",
        (key, time.time() - 180),
    )


@router.get("/{key}/batches")
def batches(
    team: str, key: str, revision: int, skill: str, selected: str = "", user=User
):
    with db._cursor() as c:
        batch_scope(c, team, key, revision, skill, user)
        versions = []
        for v in c.execute(
            "SELECT version FROM policy_releases WHERE id=? AND team=? ORDER BY version DESC",
            (skill, team),
        ).fetchall():
            profile, _ = skill_assessment.package(c, skill, v["version"], user)
            versions.append(dict(version=v["version"], digest=profile["digest"]))
        expire_batches(c, key)
        history = rows(
            c,
            """SELECT id,created,actor,status,engine,targets FROM dataset_batches
          WHERE dataset=? AND revision=? AND skill=? ORDER BY rowid DESC LIMIT 20""",
            key,
            revision,
            skill,
        )
        for row in history:
            row["targets"] = json.loads(row["targets"])
        active = next(
            (r for r in history if r["id"] == selected), history[0] if history else None
        )
        results = []
        if active:
            results = json.loads(
                c.execute(
                    "SELECT results FROM dataset_batches WHERE id=?", (active["id"],)
                ).fetchone()[0]
            )
        return dict(
            engine=engine()[1],
            versions=versions,
            history=history,
            active=active,
            results=results,
        )


def evaluate_case(client, instruction, case):
    try:
        answer = client.chat(
            [
                dict(
                    role="system",
                    content="按以下 Skill 处理用户输入。仅返回任务要求的最终文本。\n"
                    + instruction,
                ),
                dict(role="user", content=case["input"]),
            ],
            temperature=0,
        )
        receipt = (getattr(client, "receipts", None) or [{}])[-1]
        if (
            receipt.get("finish") not in (None, "stop")
            or not answer
            or len(answer) > 5000
        ):
            return dict(error="输出为空、被截断或超过 5000 字")
        return dict(
            output=answer, passed=grade([case], [answer])[0], model=receipt.get("model")
        )
    except (llm.LLMError, TimeoutError):
        return dict(error="模型调用失败或超时")


def execute_batch(team, key, body, user, batch_id, client, cases, instructions):
    # Keep model I/O outside transactions. Recheck access before each call.
    results = []
    total = len(cases) * len(instructions)
    try:
        for case in cases:
            for instruction in instructions:
                with db._cursor() as c:
                    if not c.execute(
                        "SELECT 1 FROM dataset_batches WHERE id=? AND status='running'",
                        (batch_id,),
                    ).fetchone():
                        return
                    batch_scope(c, team, key, body.revision, body.skill, user)
                results.append(evaluate_case(client, instruction, case))
                with db._cursor() as c:
                    changed = c.execute(
                        """UPDATE dataset_batches SET results=?,updated=?,status=?
                       WHERE id=? AND status='running'""",
                        (
                            json.dumps(results, ensure_ascii=False),
                            time.time(),
                            "complete" if len(results) == total else "running",
                            batch_id,
                        ),
                    )
                    if not changed.rowcount:
                        return
    finally:
        with db._cursor() as c:
            c.execute(
                "UPDATE dataset_batches SET status='interrupted' WHERE id=? AND status='running'",
                (batch_id,),
            )


@router.post("/{key}/batches")
def launch(team: str, key: str, body: Batch, background: BackgroundTasks, user=User):
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        row = batch_scope(c, team, key, body.revision, body.skill, user)
        require(
            find(c, team, key)["revision"] == body.revision,
            "评测集已更新，请重新打开",
            409,
        )
        require(
            len({v.version for v in body.targets}) == len(body.targets),
            "请选择不同的版本",
            422,
        )
        client, label = engine()
        require(client and label == body.engine, "模型配置不可用或已变化，请刷新", 409)
        instructions = []
        for v in body.targets:
            profile, files = skill_assessment.package(c, body.skill, v.version, user)
            require(profile["digest"] == v.digest, "版本内容已变化，请刷新", 409)
            instructions.append(files["SKILL.md"])
        expire_batches(c, key)
        require(
            not c.execute(
                "SELECT 1 FROM dataset_batches WHERE dataset=? AND status='running'",
                (key,),
            ).fetchone(),
            "该评测集正在运行，请稍后重试",
            409,
        )
        batch_id = _new_id("batch")
        c.execute(
            "INSERT INTO dataset_batches VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                batch_id,
                key,
                body.revision,
                body.skill,
                user,
                db._now(),
                label,
                json.dumps([v.model_dump() for v in body.targets]),
                "running",
                time.time(),
                "[]",
            ),
        )
    background.add_task(
        execute_batch,
        team,
        key,
        body,
        user,
        batch_id,
        client,
        json.loads(row["cases"]),
        instructions,
    )
    return dict(id=batch_id)


@router.post("/{key}/batches/{batch_id}/stop")
def stop(team: str, key: str, batch_id: str, user=User):
    with db._cursor() as c:
        require(quality_center.access(c, team, user))
        find(c, team, key)
        c.execute(
            "UPDATE dataset_batches SET status='stopped' WHERE dataset=? AND id=? AND status='running'",
            (key, batch_id),
        )
    return dict(ok=True)
