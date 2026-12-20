"""可替换的嵌入提供方 —— 第一批：SiliconFlow Qwen3-Embedding-0.6B（1024 维）

分工（答辩用）：
    提供方只负责「文本 → 向量」；检索层（semantic/fuse）不关心是本地还是远程。
    换模型 / 换服务商 / 换回本地 BGE，只需要改环境变量，不动 RRF 与接口。

三个提供方：
    siliconflow  远程（默认）：Qwen/Qwen3-Embedding-0.6B，1024 维，批量调用，失败抛 EmbeddingError
    fake         离线确定性（测试 / 沙箱演示）：按词与汉字二元组哈希，结果可复现
    bge          本地（评测对照用）：BAAI/bge-small-zh-v1.5，需要 sentence-transformers

向量缓存（data/embeddings.db）：
    键 = provider + model + dims + recipe_version + mode(query/document) + text_sha256
    相同文本 / 相同模型只算一次；重启、发布重建索引都优先命中缓存。
    **不同模型或维度的向量绝不混用**，缓存键不同即视为不同资产。

降级：
    远程调用超时 / 429 / 5xx / 鉴权失败 → 抛 EmbeddingError，由 fuse.search_detailed
    退回 BM25 单路并在响应里标注 degraded；连续失败 2 次熔断 30 秒，避免每次查询等超时。

安全：
    API Key 只从服务端环境变量或仓库根 .env（gitignore）读取；不写日志、不进前端/MCP/仓库。
"""
import hashlib
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parent.parent          # supercoder/
CACHE_PATH = ROOT / 'data' / 'embeddings.db'

RECIPE_VERSION = '2'                                   # 语义文本构建规则版本，改规则必须换它
DEFAULT_MODEL = 'Qwen/Qwen3-Embedding-0.6B'
DEFAULT_DIMS = 1024
DEFAULT_BASE_URL = 'https://api.siliconflow.cn/v1'
BGE_PREFIX = '为这个句子生成表示以用于检索相关文章：'
# Qwen3-Embedding 官方检索式指令：查询侧加，文档侧不加
QUERY_INSTRUCTION = ('Given a web search query, retrieve relevant passages '
                     'that answer the query.')


class EmbeddingError(RuntimeError):
    """嵌入不可用（配置缺失 / 网络 / 鉴权 / 限流 / 返回格式异常）。"""


# ---------------- 配置 ----------------

def _load_dotenv():
    """极简 .env 读取：只补未设置的环境变量，不覆盖真实进程环境变量（测试可强制 fake）。"""
    path = ROOT / '.env'
    if not path.exists():
        return
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _env(name, default=''):
    return (os.environ.get(name) or default).strip()


def recipe_version():
    """语义文本规则版本：默认 v2；评测可临时用环境变量隔离旧规则缓存。"""
    return _env('EMBEDDING_RECIPE_VERSION', RECIPE_VERSION)


# ---------------- 提供方 ----------------

class Provider:
    """提供方接口：只做「文本列表 → 归一化向量矩阵」。"""

    name = 'base'

    def __init__(self, model, dims):
        self.model = model
        self.dims = int(dims)

    def query_text(self, query):
        """查询侧文本（指令前缀等由提供方决定；文档侧不加）。"""
        return query

    def embed(self, texts):
        """texts: list[str] → np.ndarray (n, dims)，已 L2 归一化。失败抛 EmbeddingError。"""
        raise NotImplementedError

    def info(self):
        return {'provider': self.name, 'model': self.model, 'dims': self.dims,
                'recipe_version': recipe_version()}


def _hash_tokens(text):
    """fake 提供方用的确定性切分：英文/数字词 + 汉字二元组（近似字面相关性）。"""
    text = (text or '').lower()
    words = re.findall(r'[a-z0-9_]{2,}', text)
    chars = re.findall(r'[\u4e00-\u9fff]', text)
    grams = [''.join(chars[i:i + 2]) for i in range(len(chars) - 1)]
    return words + grams


class FakeProvider(Provider):
    """离线确定性提供方：同一文本永远得到同一向量，用于测试与无网络演示。"""

    name = 'fake'

    def __init__(self, model='fake-hash', dims=DEFAULT_DIMS):
        super().__init__(model, dims)

    def embed(self, texts):
        out = np.zeros((len(texts), self.dims), dtype=np.float32)
        for i, text in enumerate(texts):
            for token in _hash_tokens(text):
                idx = int(hashlib.sha256(token.encode('utf-8')).hexdigest()[:8], 16) % self.dims
                out[i, idx] += 1.0
            norm = float(np.linalg.norm(out[i]))
            if norm:
                out[i] /= norm
        return out


class SiliconFlowProvider(Provider):
    """硅基流动 /v1/embeddings（OpenAI 兼容）。

    只在文档与查询的「文本内容」上区分布局；provider 本身无状态。
    """

    name = 'siliconflow'

    def __init__(self, model=None, dims=None):
        super().__init__(model or _env('EMBEDDING_MODEL', DEFAULT_MODEL),
                         dims if dims is not None else int(_env('EMBEDDING_DIMS', str(DEFAULT_DIMS))))
        self.base_url = _env('SILICONFLOW_BASE_URL', DEFAULT_BASE_URL).rstrip('/')
        self.api_key = _env('SILICONFLOW_API_KEY')
        self.timeout = float(_env('EMBEDDING_TIMEOUT_S', '20'))
        self.batch = max(1, int(_env('EMBEDDING_BATCH', '16')))

    def query_text(self, query):
        return f'Instruct: {QUERY_INSTRUCTION}\nQuery: {query}'

    def _request(self, batch):
        body = {
            'model': self.model,
            'input': batch,
            'encoding_format': 'float',
        }
        # Qwen3 系列支持指定输出维度（MRL）；非 Qwen 模型不传，避免 400
        if self.model.startswith('Qwen/'):
            body['dimensions'] = self.dims
        headers = {'Authorization': f'Bearer {self.api_key}',
                   'Content-Type': 'application/json'}
        last_exc = None
        for attempt in range(2):                      # 429/5xx/超时重试一次
            try:
                resp = requests.post(f'{self.base_url}/embeddings', json=body,
                                     headers=headers, timeout=(5, self.timeout))
            except requests.RequestException as exc:
                last_exc = EmbeddingError(f'嵌入服务请求失败：{type(exc).__name__}')
                time.sleep(0.4 * (attempt + 1))
                continue
            if resp.status_code == 200:
                return self._parse(resp.json())
            if resp.status_code in (401, 403):
                raise EmbeddingError('嵌入服务鉴权失败（检查 SILICONFLOW_API_KEY，不要把它写进日志）')
            if resp.status_code == 429 or 500 <= resp.status_code < 600:
                last_exc = EmbeddingError(f'嵌入服务临时不可用（HTTP {resp.status_code}）')
                time.sleep(0.6 * (attempt + 1))
                continue
            raise EmbeddingError(f'嵌入服务返回 HTTP {resp.status_code}：{resp.text[:160]}')
        raise last_exc or EmbeddingError('嵌入服务不可用')

    def _parse(self, payload):
        data = payload.get('data') or []
        if len(data) != self._batch_expected:
            raise EmbeddingError(f'嵌入返回条数不对：期望 {self._batch_expected}，实际 {len(data)}')
        try:
            rows = [item['embedding'] for item in sorted(data, key=lambda x: x.get('index', 0))]
            matrix = np.asarray(rows, dtype=np.float32)
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError(f'嵌入返回格式异常：{exc}') from exc
        if matrix.ndim != 2 or matrix.shape[1] != self.dims:
            raise EmbeddingError(f'嵌入维度不符：期望 {self.dims}，实际 {matrix.shape}')
        return matrix

    def embed(self, texts):
        if not self.api_key:
            raise EmbeddingError('未配置 SILICONFLOW_API_KEY（放到服务端环境变量或 .env）')
        chunks = [texts[i:i + self.batch] for i in range(0, len(texts), self.batch)]
        rows = []
        for chunk in chunks:
            self._batch_expected = len(chunk)
            matrix = self._request(chunk)
            norms = np.linalg.norm(matrix, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            rows.append(matrix / norms)
        return np.vstack(rows).astype(np.float32)


class BGEProvider(Provider):
    """本地 BGE（评测对照用；运行链路默认不用）。"""

    name = 'bge'

    def __init__(self, model=None, dims=None):
        super().__init__(model or _env('BGE_MODEL', 'BAAI/bge-small-zh-v1.5'),
                         dims if dims is not None else int(_env('BGE_DIMS', '512')))
        self._model = None

    def query_text(self, query):
        return BGE_PREFIX + query

    def embed(self, texts):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise EmbeddingError('本地 BGE 需要 sentence-transformers（仅评测对照用）') from exc
            self._model = SentenceTransformer(self.model)
        matrix = self._model.encode(texts, normalize_embeddings=True)
        return np.asarray(matrix, dtype=np.float32)


def get_provider(name=None, model=None, dims=None):
    name = (name or _env('EMBEDDING_PROVIDER', 'siliconflow')).lower()
    if name == 'fake':
        return FakeProvider(model=model or f'fake-hash-{dims or DEFAULT_DIMS}',
                            dims=dims or DEFAULT_DIMS)
    if name == 'bge':
        return BGEProvider(model=model, dims=dims)
    if name == 'siliconflow':
        return SiliconFlowProvider(model=model, dims=dims)
    raise EmbeddingError(f'未知的 EMBEDDING_PROVIDER：{name}（可选 siliconflow / fake / bge）')


# ---------------- 向量缓存 ----------------

def _sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def cache_key(provider_name, model, dims, mode, text):
    payload = '|'.join([provider_name, model, str(dims),
                        recipe_version(), mode, _sha256(text)])
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


class VectorCache:
    """一个独立的小 SQLite：只存向量，不动平台库表结构。"""

    def __init__(self, path=None):
        path = Path(os.environ.get('EMBEDDING_CACHE_PATH') or path or CACHE_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._conn() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS vectors (
                cache_key      TEXT PRIMARY KEY,
                provider       TEXT NOT NULL,
                model          TEXT NOT NULL,
                dims           INTEGER NOT NULL,
                recipe_version TEXT NOT NULL,
                mode           TEXT NOT NULL,
                text_sha256    TEXT NOT NULL,
                vector         BLOB NOT NULL,
                created_at     TEXT NOT NULL)''')

    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute('PRAGMA journal_mode=WAL')
        return conn

    def get(self, key):
        with self._conn() as conn:
            row = conn.execute('SELECT vector FROM vectors WHERE cache_key = ?', (key,)).fetchone()
        if row is None:
            return None
        return np.frombuffer(row[0], dtype=np.float32)

    def put(self, key, *, provider, model, dims, mode, text, vector):
        with self._conn() as conn:
            conn.execute(
                'INSERT OR REPLACE INTO vectors (cache_key, provider, model, dims,'
                ' recipe_version, mode, text_sha256, vector, created_at)'
                ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (key, provider, model, dims, recipe_version(), mode, _sha256(text),
                 np.asarray(vector, dtype=np.float32).tobytes(),
                 time.strftime('%Y-%m-%d %H:%M:%S')))

    def count(self):
        with self._conn() as conn:
            return conn.execute('SELECT COUNT(*) FROM vectors').fetchone()[0]


# ---------------- 服务门面 ----------------

class EmbeddingService:
    """缓存 + 批量 + 熔断 + 统计。索引层只调 embed_documents / embed_query。"""

    def __init__(self, provider=None, cache=None):
        self.provider = provider or get_provider()
        self.cache = cache or VectorCache()
        self._lock = threading.Lock()
        self._failure_streak = 0
        self._open_until = 0.0
        self.stats = {'embed_texts': 0, 'cache_hits': 0, 'cache_misses': 0,
                      'api_calls': 0, 'failures': 0,
                      'last_latency_ms': None, 'last_error': '', 'last_ok_at': ''}

    # ---- 对外 ----

    def embed_documents(self, texts):
        return self._embed(texts, 'document')

    def embed_query(self, query):
        text = self.provider.query_text(query)
        return self._embed([text], 'query')[0]

    def info(self):
        data = self.provider.info()
        data.update({
            'cache_path': str(self.cache.path),
            'cached_vectors': self.cache.count(),
            'breaker_open': time.time() < self._open_until,
            **self.stats,
        })
        return data

    # ---- 内部 ----

    def _embed(self, texts, mode):
        rows = [None] * len(texts)
        with self._lock:
            self.stats['embed_texts'] += len(texts)
            keys, unique = [], {}
            for i, text in enumerate(texts):
                key = cache_key(self.provider.name, self.provider.model,
                                self.provider.dims, mode, text)
                keys.append((i, key, text))
                unique.setdefault(key, text)
            missing_keys = []
            for i, key, text in keys:
                if rows[i] is not None:
                    continue
                vector = self.cache.get(key)
                if vector is not None:
                    rows[i] = vector
                    self.stats['cache_hits'] += 1
                else:
                    self.stats['cache_misses'] += 1
                    if key not in missing_keys:
                        missing_keys.append(key)
            if not missing_keys:
                self.stats['last_latency_ms'] = 0.0
                return np.vstack(rows)

            if time.time() < self._open_until:
                raise EmbeddingError(f"语义服务熔断中（最近错误：{self.stats['last_error']}）")

            started = time.perf_counter()
            try:
                batch_texts = [unique[key] for key in missing_keys]
                vectors = self.provider.embed(batch_texts)
            except EmbeddingError as exc:
                self.stats['failures'] += 1
                self.stats['last_error'] = str(exc)[:300]
                self._failure_streak += 1
                if self._failure_streak >= 2:
                    self._open_until = time.time() + 30
                raise
            except Exception as exc:                      # 提供方内部 bug 也走降级
                self.stats['failures'] += 1
                self.stats['last_error'] = f'{type(exc).__name__}: {exc}'[:300]
                self._failure_streak += 1
                raise EmbeddingError(self.stats['last_error']) from exc
            self.stats['api_calls'] += 1
            self._failure_streak = 0
            self._open_until = 0.0
            for key, vector in zip(missing_keys, vectors):
                self.cache.put(key, provider=self.provider.name, model=self.provider.model,
                               dims=self.provider.dims, mode=mode,
                               text=unique[key], vector=vector)
            self.stats['last_latency_ms'] = round((time.perf_counter() - started) * 1000, 1)
            self.stats['last_ok_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
            for i, key, _text in keys:
                if rows[i] is None:
                    rows[i] = self.cache.get(key)
            return np.vstack(rows)


_service = None
_service_lock = threading.Lock()


def get_service():
    global _service
    with _service_lock:
        if _service is None:
            _service = EmbeddingService()
    return _service


def reset_service():
    """测试 / 评测切换提供方时重置（不动缓存文件）。"""
    global _service
    with _service_lock:
        _service = None


if __name__ == '__main__':
    # 自检：离线确定性提供方 + 缓存命中 + 维度信息
    os.environ.setdefault('EMBEDDING_PROVIDER', 'fake')
    os.environ.setdefault('EMBEDDING_CACHE_PATH', str(ROOT / '.tmp' / 'embedding-selfcheck.db'))
    reset_service()
    svc = get_service()
    vecs = svc.embed_documents(['CAN 日志解析', 'CAN 日志解析', '代码评审'])
    print('provider:', svc.info())
    print('shape:', vecs.shape, 'norm:', np.linalg.norm(vecs, axis=1))
    again = svc.embed_documents(['CAN 日志解析'])
    print('缓存后再次调用 stats:', svc.stats, 'same=', bool((again[0] == vecs[0]).all()))
