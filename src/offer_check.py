"""Deterministic DOCX policy tests. No model output is executed as code."""

from io import BytesIO
import json
import re

from docx import Document

CASES = {
    "正文跨格式占位符": "join_runs",
    "同段重复字段": "replace_all",
    "嵌套表格": "nested_tables",
    "页眉页脚": "headers_footers",
    "保留启用条款并去标记": "keep_enabled",
    "禁用时忽略金额并删除条款": "drop_disabled",
    "禁用时删除独立标题": "drop_heading",
    "检查未解析标记": "audit_markers",
    "检查必填字段遗漏": "audit_values",
    "隐藏天数与编号误报": "audit_units",
}


def proposal_prompt(cases, revising=False):
    allowed = {case: CASES[case] for case in cases}
    prompt = """
本项目启用 Word 策略验证器。仅新建技能的 body 结尾须有一个独立的 fenced json 代码块，格式 {"operations":["操作名"]}。
此块为可执行的声明式操作清单，只选正文有明确步骤且本次有证据的操作。无技能基线仅在正文单个 run 内替换一次普通字段。
按独立方法组织提案，不要合成一项覆盖所有操作。每项操作必须与本项 cases 一一对应。未授权分支不得加入操作清单，即使材料提到了该分支。
本轮授权用例与操作对应关系如下。"""
    prompt += json.dumps(allowed, ensure_ascii=False)
    if revising:
        prompt += REVISION_PROMPT
        prompt += "已有方法只通过 additional_operations 增补操作。edits 内绝对禁止代码块或操作清单，只写自然语言。"
    return prompt


REVISION_PROMPT = """
已有技能的输出协议优先于前述新建示例。逐项依据证据判断并使用下列准确 JSON 结构。
1. 保留或暂缓用 decision=keep 或 defer，只给 title、reason。
2. 更新项禁止输出 body，不要自行重写 json 代码块。每项按此结构：
{"decision":"update","title":"与 active_skills 逐字相同","abstract":"修订后的用途","pages":["页面别名"],"reason":"为什么值得升级","previous_digest":"照抄 active_skills.digest","diagnosis":[{"observation":"实测差异","cause":"原因","evidence":"实测证据","preserve":"旧能力","counterexample":"例外","change":"新做法"}],"edits":[{"action":"append","text":"新增小节 Markdown，只写本次有证据的新操作步骤、边界、回归检查"}],"additional_operations":["选取本次新增且已证实的操作名"]}
系统会据 additional_operations 自动对声明清单做局部替换，自动保留原操作和用例，无新增操作请 keep 或 defer。不要为原有方法另起名称。仅与旧技能独立的新方法才使用 body 和完整清单。
"""


def extend_manifest(previous, item):
    """Compile a declarative delta to a digest-bound edit, retaining every existing operation."""
    additions = item.get("additional_operations")
    if not additions:
        return
    if not isinstance(additions, list) or not item.get("edits") or not previous:
        raise ValueError("新增操作需附旧技能和对应步骤修改")
    original = operations(previous)
    combined = original.union(additions)
    if combined == original or combined - set(CASES.values()):
        raise ValueError("需要受支持的新增操作")
    anchor = re.search(r"\x60{3}json\s*(\{.*?\})\s*\x60{3}", previous, re.S)[1]
    text = json.dumps(dict(operations=sorted(combined)), separators=(",", ":"))
    item["edits"] = [*item["edits"], dict(action="replace", anchor=anchor, text=text)]


def operations(body):
    if not body:
        return set()
    blocks = re.findall(r"\x60{3}json\s*(\{.*?\})\s*\x60{3}", body, re.S)
    if len(blocks) != 1:
        raise ValueError("需要唯一的 JSON 操作清单")
    ops = set(json.loads(blocks[0])["operations"])
    if not ops or ops - set(CASES.values()):
        raise ValueError("Word 操作名无效")
    return ops


def fill(p, ops):
    runs = p.runs
    if "join_runs" in ops:
        for match in reversed(list(re.finditer(r"\{\{NAME\}\}", p.text))):
            cursor = 0
            for run in runs:
                end = cursor + len(run.text)
                if cursor < match.end() and end > match.start():
                    run.text = (
                        run.text[: max(0, match.start() - cursor)]
                        + ("Lin" if cursor <= match.start() else "")
                        + run.text[max(0, match.end() - cursor) :]
                    )
                cursor = end
            if "replace_all" not in ops:
                break
    else:
        for run in runs:
            run.text = run.text.replace(
                "{{NAME}}", "Lin", -1 if "replace_all" in ops else 1
            )


def evaluate(body, case):
    ops = operations(body)
    if case not in CASES:
        raise ValueError("未知独立用例")
    doc = Document()
    p = doc.add_paragraph()
    if case == "正文跨格式占位符":
        p.add_run("Dear ")
        p.add_run("{{NA").bold = True
        p.add_run("ME}}")
        p.add_run("!").italic = True
    elif case == "同段重复字段":
        p.add_run("{{NAME}} / {{NAME}}")
    elif case == "嵌套表格":
        nested = doc.add_table(1, 1).cell(0, 0).add_table(1, 1).cell(0, 0)
        nested.text = "{{NAME}}"
        if "nested_tables" in ops:
            fill(nested.paragraphs[0], ops)
    elif case == "页眉页脚":
        for part in (doc.sections[0].header, doc.sections[0].footer):
            part.paragraphs[0].text = "{{NAME}}"
            if "headers_footers" in ops:
                fill(part.paragraphs[0], ops)
    elif case == "隐藏天数与编号误报":

        def leaks(text):
            if "audit_units" in ops:
                return bool(re.search(r"\b14\s+days?\b", text, re.I))
            return "14" in text

        p.text = "Office 01423"
        checks = dict(
            accept_code=not leaks(p.text), detect_duration=leaks(p.text + " / 14 days")
        )
        return int(not all(checks.values())), checks
    elif case.startswith("检查"):
        missing = case == "检查必填字段遗漏"
        p.text = "Offer for " + ("" if missing else "{{NAME}}")

        def audit(text):
            return bool(
                ("audit_markers" in ops and re.search(r"\{\{.+?\}\}", text))
                or ("audit_values" in ops and missing and "Lin" not in text)
            )

        checks = dict(
            defect_detected=audit(p.text), valid_accepted=not audit("Offer for Lin")
        )
        return int(not all(checks.values())), checks
    else:
        enabled = case.startswith("保留")
        heading = case.endswith("独立标题")
        p.text = "Offer"
        if heading:
            h = doc.add_paragraph("Moving support")
        section = doc.add_paragraph("{{IF_RELOCATION}}Grant 7200{{END_IF_RELOCATION}}")
        doc.add_paragraph("Regards")
        if enabled and "keep_enabled" in ops:
            section.text = section.text.replace("{{IF_RELOCATION}}", "").replace(
                "{{END_IF_RELOCATION}}", ""
            )
        if not enabled and "drop_disabled" in ops:
            section._p.getparent().remove(section._p)
            if heading and "drop_heading" in ops:
                h._p.getparent().remove(h._p)
    fill(p, ops)
    data = BytesIO()
    doc.save(data)
    data.seek(0)
    actual = Document(data)
    p = actual.paragraphs[0]
    if case == "正文跨格式占位符":
        checks = dict(
            value=p.text == "Dear Lin!",
            styles=bool(
                p.runs[1].bold and p.runs[-1].italic and p.runs[1].text == "Lin"
            ),
        )
    elif case == "同段重复字段":
        checks = dict(repeated=p.text == "Lin / Lin")
    elif case == "嵌套表格":
        checks = dict(
            nested=actual.tables[0].cell(0, 0).tables[0].cell(0, 0).text == "Lin"
        )
    elif case == "页眉页脚":
        checks = {
            part: getattr(actual.sections[0], part).paragraphs[0].text == "Lin"
            for part in ("header", "footer")
        }
    else:
        checks = dict(
            paragraphs=[x.text for x in actual.paragraphs]
            == ["Offer"] + (["Grant 7200"] if enabled else []) + ["Regards"]
        )
    return int(not all(checks.values())), checks
