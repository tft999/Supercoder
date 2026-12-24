"""Read a completed local Harness session for an explicitly selected task.

Only public conversation text and tool receipts are returned. No model reasoning,
system messages, tool arguments, or raw tool output are exported.
"""

import hashlib
import json
from pathlib import Path
import re
import zstandard


def read_turns(log: Path, project_id: str, task_id: str):
    if log.name != "session.v4.jsonl.zstd" or not re.fullmatch(
        r"session-[0-9a-f-]{36}", log.parent.name
    ):
        raise ValueError("请选择 Harness 原生会话文件")
    with log.open("rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as reader:
        import io

        return extract(io.TextIOWrapper(reader, encoding="utf-8"), project_id, task_id)


def extract(lines, project_id, task_id):
    turns = []
    selected = False
    matched = False
    for line in lines:
        event = json.loads(line)
        kind = event["type"]
        data = event.get("data", {})
        if kind == "user/message" and data.get("source", {}).get("kind") == "user":
            turns.append(dict(user=plain(data), assistant="", tools=[], complete=False))
        if not turns:
            continue
        turn = turns[-1]
        if kind == "tool/call":
            name = data["name"]
            args = data["arguments"]
            if name.startswith("mcp__teamproject__"):
                if isinstance(args, str):
                    args = json.loads(args)
                if name.endswith("__select_project"):
                    selected = args.get("project_id") == project_id
                    if not selected:
                        raise ValueError("会话含其他项目，不能整段归档")
                if selected and args.get("task_id") == task_id:
                    matched = True
            turn["tools"].append(dict(tool=name, call_id=data["callId"]))
        if kind == "tool/result":
            message = data["message"]
            for receipt in reversed(turn["tools"]):
                if receipt["call_id"] == message["toolCallId"]:
                    receipt.update(
                        status="error" if message.get("isError") else "completed",
                        text_sha256=hashlib.sha256(plain(message).encode()).hexdigest(),
                    )
                    break
        if kind == "assistant/message":
            text = plain(data["message"])
            if text:
                turn["assistant"] = text
        if kind == "turn/end":
            turn["complete"] = data.get("reason", {}).get("kind") == "completed"
    if not turns or not matched or not selected:
        raise ValueError("会话未关联指定项目和任务")
    if not all(t["complete"] and t["assistant"] for t in turns):
        raise ValueError("会话尚未正常完成")
    return turns


def plain(message):
    return "\n".join(
        block["text"] for block in message["content"] if block.get("type") == "text"
    )
