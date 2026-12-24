"""Library configuration, bounded text extraction and source metadata."""

import base64
import io
import ipaddress
import json
import socket
import zipfile
from urllib.parse import urlsplit, urljoin
from typing import Literal
import urllib3
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_PROMPT = "按业务主题组织知识。合并重复规则，区分适用条件，列出例外。资料有冲突时保留分歧和出处。"
FORMATS = set(
    "txt md pdf docx pptx xlsx csv html htm json yaml yml py js ts go java cpp c h sql rs sh xml log".split()
)


def migrate(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS kb_options(library TEXT PRIMARY KEY, settings TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS kb_metadata(item TEXT PRIMARY KEY, details TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS kb_originals(item TEXT PRIMARY KEY, content BLOB);
    """)
    if c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_files'"
    ).fetchone() and "project" not in {
        r[1] for r in c.execute("PRAGMA table_info(work_files)")
    }:
        c.executescript("""
        BEGIN IMMEDIATE;
        ALTER TABLE work_files RENAME TO old_work_files;
        CREATE TABLE work_files(id TEXT PRIMARY KEY,username TEXT,name TEXT,task TEXT,version INTEGER,created TEXT,data BLOB,project TEXT DEFAULT '',UNIQUE(username,project,name,task,version));
        INSERT INTO work_files SELECT * ,'' FROM old_work_files;
        DROP TABLE old_work_files;
        COMMIT;
        """)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS work_files(id TEXT PRIMARY KEY, username TEXT, name TEXT, task TEXT,
        version INTEGER, created TEXT, data BLOB,project TEXT DEFAULT '', UNIQUE(username,project,name,task,version));
    CREATE TABLE IF NOT EXISTS kb_clients(username TEXT, client TEXT, last_seen TEXT, PRIMARY KEY(username,client));
    CREATE TABLE IF NOT EXISTS kb_tool_settings(context TEXT PRIMARY KEY, search INTEGER, artifacts INTEGER);
    """)


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Options(Input):
    automation: Literal["off", "review", "auto"] = "off"
    embedding_model: str = "local"
    rerank: bool = False
    category: Literal["document", "faq"] = "document"
    description: str = Field(default="", max_length=400)
    wiki: bool = True
    retrieve_docs: bool = True
    mode: Literal["manual", "assisted"] = "assisted"
    density: Literal["focused", "standard", "detailed"] = "standard"
    focus: list[str] = Field(default_factory=list, max_length=10)
    size: int = Field(default=640, ge=128, le=4096)
    overlap: int = Field(default=120, ge=0, le=1024)
    split: Literal["fixed", "paragraph"] = "fixed"
    strategy: Literal["keyword", "vector", "hybrid"] = "keyword"
    limit: int = Field(default=30, ge=1, le=50)
    threshold: float = Field(default=0, ge=0, le=1)
    keep: bool = False
    summary: bool = True
    members_upload: bool = True
    members_edit: bool = False
    members_wiki: bool = False
    allow_share: bool = True
    agent: bool = True

    @model_validator(mode="after")
    def validate_options(self):
        if self.category == "faq":
            self.wiki = False
            self.retrieve_docs = True
        from knowledge_cloud import MODELS

        if self.embedding_model != "local" and self.embedding_model not in MODELS:
            raise ValueError("不支持的嵌入模型")
        if not self.wiki or self.mode == "manual":
            self.automation = "off"
        if not self.wiki and not self.retrieve_docs:
            raise ValueError("至少开启文档检索或 Wiki")
        if self.overlap >= self.size:
            raise ValueError("重叠长度应小于分块大小")
        if self.overlap > self.size * 0.8:
            raise ValueError("重叠长度不能超过分块的 80%")
        if any(len(x) > 60 for x in self.focus):
            raise ValueError("提取重点过长")
        return self


class Setup(Input):
    name: str = Field(min_length=1, max_length=80)
    prompt: str = Field(default=DEFAULT_PROMPT, min_length=1, max_length=5000)
    options: Options = Field(default_factory=Options)


class Metadata(Input):
    folder: str = Field(default="", max_length=260)
    tags: list[str] = Field(default_factory=list, max_length=20)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    exclude: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def clean(self):
        if any(len(s) > 160 for s in self.tags + self.aliases + self.exclude):
            raise ValueError("标签或问题过长")
        return self


class Document(Metadata):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(default="", max_length=500000)
    file: str = Field(default="", max_length=8000000)
    format: str = "txt"
    url: str = Field(default="", max_length=2048)
    artifact: str = ""
    faq: bool = False


def options(c, lid):
    r = c.execute("SELECT settings FROM kb_options WHERE library=?", (lid,)).fetchone()
    return (Options.model_validate_json(r[0]) if r else Options()).model_dump()


def write_options(c, lid, config):
    c.execute(
        "INSERT OR REPLACE INTO kb_options VALUES(?,?)", (lid, config.model_dump_json())
    )


def metadata(c, key):
    row = c.execute("SELECT details FROM kb_metadata WHERE item=?", (key,)).fetchone()
    return json.loads(row[0]) if row else dict(Metadata().model_dump(), source="文档")


def write_metadata(c, key, data):
    c.execute(
        "INSERT OR REPLACE INTO kb_metadata VALUES(?,?)",
        (key, json.dumps(data, ensure_ascii=False)),
    )


def public_html(url):
    """Only HTTPS public origins. Pin the checked address for every redirect."""
    for _ in range(4):
        target = urlsplit(url)
        host = (target.hostname or "").encode("idna").decode()
        if (
            target.scheme != "https"
            or target.port not in (None, 443)
            or not host
            or target.username is not None
            or "%" in host
        ):
            raise ValueError()
        addr = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)[0][4][0]
        ip = ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError()
        pool = urllib3.HTTPSConnectionPool(
            addr,
            port=443,
            assert_hostname=host,
            server_hostname=host,
            timeout=urllib3.Timeout(connect=4, read=8),
        )
        res = None
        try:
            res = pool.urlopen(
                "GET",
                "/"
                + target.path.lstrip("/")
                + ("?" + target.query if target.query else ""),
                headers={"Host": host, "Accept-Encoding": "identity"},
                retries=False,
                redirect=False,
                preload_content=False,
            )
            if res.status in (301, 302, 303, 307, 308):
                url = urljoin(url, res.headers["Location"])
                continue
            if (
                res.status != 200
                or res.headers.get("Content-Type", "").split(";")[0].strip()
                != "text/html"
                or res.headers.get("Content-Encoding", "identity") != "identity"
            ):
                raise ValueError()
            data = res.read(3000001)
            if len(data) > 3000000:
                raise ValueError()
            return data
        finally:
            if res is not None:
                res.close()
            pool.close()
    raise ValueError()


def decode(encoded):
    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise HTTPException(422, "文件编码错误") from exc


def parse(data, fmt):
    fmt = fmt.lower()
    if fmt not in FORMATS:
        raise HTTPException(422, "该格式无法提取文字")
    try:
        if fmt in ("docx", "xlsx", "pptx"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > 40000000:
                    raise ValueError()
        if fmt == "pdf":
            from pypdf import PdfReader

            pdf = PdfReader(io.BytesIO(data))
            if len(pdf.pages) > 150:
                raise HTTPException(413, "最多支持 150 页")
            return "\n\n".join(p.extract_text() or "" for p in pdf.pages)
        if fmt == "docx":
            from docx import Document as Word

            word = Word(io.BytesIO(data))
            return "\n".join(
                [p.text for p in word.paragraphs]
                + [
                    " | ".join(cell.text for cell in row.cells)
                    for table in word.tables
                    for row in table.rows
                ]
            )
        if fmt == "xlsx":
            from openpyxl import load_workbook

            wb = load_workbook(
                io.BytesIO(data), read_only=True, data_only=True, keep_links=False
            )
            out = []
            try:
                for sheet in wb:
                    out.append("## " + sheet.title)
                    if (sheet.max_row or 0) * (sheet.max_column or 0) > 300000:
                        raise ValueError()
                    for row in sheet.values:
                        out.append(" | ".join("" if v is None else str(v) for v in row))
            finally:
                wb.close()
            return "\n".join(out)
        if fmt == "pptx":
            from pptx import Presentation

            out = []
            for n, slide in enumerate(Presentation(io.BytesIO(data)).slides, 1):
                out.append(f"## 第 {n} 页")
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        out.append(shape.text)
                    if shape.has_table:
                        out.extend(
                            " | ".join(c.text for c in row.cells)
                            for row in shape.table.rows
                        )
            return "\n".join(out)
        if fmt in ("html", "htm"):
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(data, "html.parser")
            for tag in soup(["script", "style", "noscript", "iframe", "svg"]):
                tag.decompose()
            return soup.get_text("\n", strip=True)
        return data.decode("utf-8-sig")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            422, "无法提取文本，请检查文件格式、编码或加密状态"
        ) from exc


def material(c, user, doc):
    data = None
    fmt = doc.format
    source = "问答" if doc.faq else "手写"
    if sum(bool(v) for v in (doc.file, doc.artifact, doc.url, doc.body)) != 1:
        raise HTTPException(422, "请选择一种资料来源")
    if doc.faq and not doc.body:
        raise HTTPException(422, "请填写标准答案")
    if doc.artifact:
        row = c.execute(
            "SELECT name,data FROM work_files WHERE id=? AND username=?",
            (doc.artifact, user),
        ).fetchone()
        if not row:
            raise HTTPException(404, "找不到工作成果")
        data = row["data"]
        fmt = row["name"].split(".")[-1].lower()
        source = "工作成果"
    elif doc.file:
        data = decode(doc.file)
        source = "文件"
    elif doc.url:
        try:
            data = public_html(doc.url)
        except Exception as exc:
            raise HTTPException(
                422, "仅支持可公开访问的 HTTPS 静态网页，无法读取时请导入 HTML 文件"
            ) from exc
        fmt = "html"
        source = "网页"
    text = parse(data, fmt) if data is not None else doc.body
    return (
        text.strip(),
        data,
        dict(
            doc.model_dump(include=set(Metadata.model_fields)),
            source=source,
            format=fmt,
            url=doc.url,
        ),
    )


def passages(text, config):
    start = 0
    while start < len(text):
        end = min(len(text), start + config["size"])
        if end < len(text) and config["split"] == "paragraph":
            pos = text.rfind(
                "\n", start + max(config["size"] // 2, config["overlap"] + 1), end
            )
            if pos != -1:
                end = pos + 1
        yield start, text[start:end]
        if end == len(text):
            break
        start = end - config["overlap"]
