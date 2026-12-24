"""SiliconFlow adapters used only by explicitly enabled libraries."""

from pathlib import Path
from functools import lru_cache
import json
import os
import requests
import numpy as np
import embedding
import db
import llm

MODELS = {
    "BAAI/bge-m3": 1024,
    "BAAI/bge-large-zh-v1.5": 1024,
    "BAAI/bge-large-en-v1.5": 1024,
    "Qwen/Qwen3-Embedding-0.6B": 1024,
    "Qwen/Qwen3-Embedding-4B": 1024,
    "Qwen/Qwen3-Embedding-8B": 1024,
    "Qwen/Qwen3-VL-Embedding-8B": 4096,
}
CHAT = "Qwen/Qwen2.5-7B-Instruct"
RANK = "BAAI/bge-reranker-v2-m3"
ENDPOINT = "https://api.siliconflow.cn/v1"


def credential():
    env = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if env:
        return env
    if os.name == "nt":
        try:
            import win32crypt

            path = (
                Path(__file__).resolve().parents[1]
                / ".runtime"
                / "desk-siliconflow.dpapi"
            )
            return win32crypt.CryptUnprotectData(
                path.read_bytes(), None, None, None, 1
            )[1].decode()
        except Exception:
            return ""
    return ""


class CloudError(RuntimeError):
    pass


def request(path, payload):
    key = credential()
    if not key:
        raise CloudError("服务端没有硅基流动凭据")
    day, model = db._now()[:10], payload["model"]
    with db._cursor() as c:
        c.execute("BEGIN IMMEDIATE")
        cap, off = c.execute("SELECT cap,off FROM desk_limits WHERE id=1").fetchone()
        if off or (
            cap
            and c.execute(
                "SELECT coalesce(sum(calls),0) FROM desk_usage WHERE day=?", (day,)
            ).fetchone()[0]
            >= cap
        ):
            raise CloudError("企业已暂停云端调用或已达到当日上限")
        c.execute(
            "INSERT INTO desk_usage(day,model,calls) VALUES(?,?,1) ON CONFLICT(day,model) DO UPDATE SET calls=calls+1",
            (day, model),
        )
    tokens, failed = 0, 1
    try:
        r = requests.post(
            ENDPOINT + "/" + path,
            headers={"Authorization": "Bearer " + key},
            json=payload,
            allow_redirects=False,
            timeout=(5, 60 if path == "chat/completions" else 15),
        )
        if r.status_code != 200:
            raise CloudError(f"硅基流动 {path} 请求失败 · HTTP {r.status_code}")
        response = r.json()
        tokens = int((response.get("usage") or {}).get("total_tokens") or 0)
        failed = 0
        return response
    except (requests.RequestException, ValueError) as exc:
        raise CloudError("硅基流动连接或响应异常") from exc
    finally:
        with db._cursor() as c:
            c.execute(
                "UPDATE desk_usage SET tokens=tokens+?, failures=failures+? WHERE day=? AND model=?",
                (tokens, failed, day, model),
            )


class CloudProvider(embedding.Provider):
    name = "desk-siliconflow"

    def query_text(self, query):
        if self.model.startswith("Qwen/"):
            return f"Instruct: {embedding.QUERY_INSTRUCTION}\nQuery: {query}"
        if self.model == "BAAI/bge-large-zh-v1.5":
            return embedding.BGE_PREFIX + query
        return query

    def embed(self, texts):
        result = []
        for pos in range(0, len(texts), 12):
            batch = texts[pos : pos + 12]
            payload = dict(model=self.model, input=batch, encoding_format="float")
            if self.model.startswith("Qwen/Qwen3-Embedding"):
                payload["dimensions"] = self.dims
            data = request("embeddings", payload)["data"]
            data = sorted(data, key=lambda x: x["index"])
            if [r["index"] for r in data] != list(range(len(batch))):
                raise CloudError("向量序号异常")
            matrix = np.asarray([v["embedding"] for v in data], dtype=np.float32)
            if matrix.shape != (len(batch), self.dims) or not np.isfinite(matrix).all():
                raise CloudError("向量格式不正确")
            norm = np.linalg.norm(matrix, axis=1, keepdims=True)
            if np.any(norm <= 0):
                raise CloudError("返回了空向量")
            result.append(matrix / norm)
        return np.vstack(result)


@lru_cache(maxsize=12)
def _service(model, folder):
    return embedding.EmbeddingService(
        CloudProvider(model, MODELS[model]),
        embedding.VectorCache(Path(folder) / "desk-vectors.db"),
    )


def vectors(model):
    return _service(model, str(Path(db.DB_PATH).parent))


def rerank(query, texts):
    data = request(
        "rerank", dict(model=RANK, query=query, documents=texts, top_n=len(texts))
    )["results"]
    scores = {int(r["index"]): float(r["relevance_score"]) for r in data}
    if set(scores) != set(range(len(texts))) or not all(
        0 <= v <= 1 for v in scores.values()
    ):
        raise CloudError("重排序结果异常")
    return scores


class WikiClient:
    name = "SiliconFlow · " + CHAT

    def chat(self, messages, max_tokens=3500, **kwargs):
        payload = dict(
            model=CHAT, messages=messages, max_tokens=max_tokens, temperature=0.1
        )
        if kwargs.get("json_mode"):
            payload["response_format"] = {"type": "json_object"}
        try:
            choice = request("chat/completions", payload)["choices"][0]
            if choice.get("finish_reason") == "length":
                raise CloudError("生成超出长度限制")
            return choice["message"]["content"].strip()
        except (CloudError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise llm.LLMError("Wiki 模型调用失败") from exc


def generate(system, packet):
    text = WikiClient().chat(
        [
            dict(role="system", content=system),
            dict(role="user", content=json.dumps(packet, ensure_ascii=False)),
        ],
        json_mode=True,
        max_tokens=3800,
    )
    return json.loads(text)
