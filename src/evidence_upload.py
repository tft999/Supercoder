"""Project evidence preview and confirmation. No server-side file paths."""
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import PurePath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

import project_knowledge as pk
import sharing

_SECRET = secrets.token_bytes(32)
MAX_BYTES = 64 * 1024


class Upload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=MAX_BYTES)
    filename: str = Field(default="",max_length=128)
    source_type: Literal["human_document","agent_trace","task_feedback"] = "human_document"
    task_id: str = ""
    summary: str = Field(default="",max_length=500)
    authority_level: Literal["","enterprise","team","project","personal"] = ""
    via_agent: Literal["dsh","web"] = "dsh"
    confirmation: str = Field(default="",max_length=128)


def _sign(data, expires):
    return hmac.new(_SECRET, f"{expires}:{data}".encode(), hashlib.sha256).hexdigest()


@pk.atomic_write
def upload(project_id, user, body):
    if not user:
        raise pk.Forbidden("登录后才能上传")
    conn = pk._connect()
    sharing.membership(conn,project_id,user)
    project = pk.get_project(project_id)["project"]
    if body.task_id and pk.get_task(body.task_id)["project_id"]!=project_id:
        raise pk.NotFound("任务不属于此项目")
    text = body.content
    name = body.filename
    if name and (re.search(r'[\\/:\x00-\x1f]', name) or name in (".","..")
                 or PurePath(name).suffix.lower() not in {".md",".txt",".jsonl",".json",".csv",".log",".rst"}):
        raise pk.KnowledgeError("仅接受纯文件名与 UTF-8 文本，不读取本机路径")
    if not text.strip() or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]",text) or len(text.encode())>MAX_BYTES:
        raise pk.KnowledgeError("请提供非空 UTF-8 文本，大小不超过 64 KiB")
    digest = pk._digest(text)
    params = body.model_dump(exclude={"confirmation"})
    signed = json.dumps([project_id,user,params],sort_keys=True,ensure_ascii=False)
    existing = conn.execute("""SELECT id FROM raw_sources WHERE project_id=? AND task_id=?
        AND content_digest=? AND source_type=? AND authority_level=? AND feedback_id IS NULL
        ORDER BY captured_at LIMIT 1""",(project_id,body.task_id,digest,body.source_type,body.authority_level)).fetchone()
    meta = dict(project_id=project_id,project=project["name"],actor=user,task_id=body.task_id,
                filename=name,source_type=body.source_type,bytes=len(text.encode()),
                digest=digest,duplicate=bool(existing),raw_id=existing[0] if existing else None)
    now = int(time.time())
    if not body.confirmation:
        expires = now+900
        return dict(meta,preview=True,excerpt=text[:800],truncated=len(text)>800,
                    confirmation=f"{expires}.{_sign(signed,expires)}")
    expires, _, sig = body.confirmation.partition(".")
    if (not expires.isascii() or not expires.isdigit() or int(expires)<now
            or not sig.isascii() or not hmac.compare_digest(sig,_sign(signed,expires))):
        raise pk.Conflict("确认凭据失效或内容、用户、项目发生变化，请重新预览")
    if not existing:
        row = pk.add_raw_source(project_id,actor=user,**params)
        meta["raw_id"] = row["id"]
    return dict(meta,preview=False)
