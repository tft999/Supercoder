"""Evidence-based incremental skill revision."""
import hashlib
import re

PROMPT = """
普通 Skill 演化分两步。先诊断，后编辑。诊断记录 diagnosis 数组，每项含 observation、cause、evidence、
preserve（需保留的旧能力）、counterexample（新增规则不适用的情况）、change（拟修改的行为）。
区分技能错误、执行未遵循、环境异常、独立新能力、重复经验。无可推广变化就 decision=defer 并说明理由。
update 原有技能时提供 previous_digest 和 edits，不重复生成完整 body。
edits 使用 action=replace/insert_after/append，text 为新文本，前两者提供唯一原文 anchor。
新增时提供完整 body。变更范围以证据为准。切勿从一个成功样例推断所有条件，勿把某实例字段名推广为通则。
反例推演后再写入规则，保留有效旧规则与未验证边界。必要时删除错误规则，以唯一 anchor 做 replace。
Skill 只提交 Markdown 正文与局部编辑。
"""

MARK = "\n\n<!-- skill-package-v1 -->\n"
def evidence_excerpt(text, limit=16000):
    """Preserve final findings when one trace item exceeds the context allowance."""
    if len(text)<=limit:return text
    return text[:limit//2]+"\n[中间片段省略]\n"+text[-limit//2:]

def normalized(body):
    text=body
    # Ignore isolated trailing separators, retain code and indentation semantics.
    text=re.sub(r"(?:\n\s*---\s*)+$","",text.rstrip()).strip()
    return text

def revise(previous,data):
    if data.get("files") or MARK.strip() in str(data.get("body", "")):
        raise ValueError("Skill 当前仅支持 Markdown 正文")
    before=previous
    if data.get("edits"):
        if data.get("body"):raise ValueError("局部编辑不能同时提交 body")
        if data.get("previous_digest")!="sha256:"+hashlib.sha256(previous.encode()).hexdigest():
            raise ValueError("旧技能摘要不符")
        if not data.get("diagnosis"):raise ValueError("修订前需提供证据诊断与反例")
        text=before
        for e in data["edits"]:
            action=e["action"];anchor=e.get("anchor","");new=e["text"]
            if action=="append":text+="\n\n"+new
            else:
                if not anchor or text.count(anchor)!=1:raise ValueError("anchor 必须唯一")
                if action=="replace":text=text.replace(anchor,new,1)
                elif action=="insert_after":text=text.replace(anchor,anchor+"\n"+new,1)
                else:raise ValueError("未知编辑动作")
    else:
        if previous and data.get("body"):raise ValueError("已有 Skill 请用 edits 局部修改")
        text=data.get("body") or before
    result=text
    if previous and normalized(previous)==normalized(result):
        raise ValueError("没有实质变更，请暂缓修订")
    return result
