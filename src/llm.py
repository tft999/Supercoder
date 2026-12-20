"""可替换的 LLM 客户端（OpenAI 兼容 /v1/chat/completions）。

用途：
  - Harness 自动修复：把失败用例、原 handler、测试用例交给模型，返回修复后的 handler
  - Agent Execution 计划：把 goal + 可执行 skill 清单交给模型，返回 steps JSON

默认不启用远程模型（LLM_PROVIDER=none），避免在离线/无 Key 时每个请求等网络。
本机要启用：在 .env 设
    LLM_PROVIDER=deepseek
    LLM_MODEL=deepseek-chat
    DEEPSEEK_API_KEY=...
（也支持 LLM_PROVIDER=siliconflow + SILICONFLOW_API_KEY）
离线测试用 FakeLLM 直接注入，不经过网络。

注意：LLM 输出是不可信数据；调用方必须校验（例如修复代码要 compile、计划里的
skill 必须存在、输入必须是 dict），不能把模型输出直接当代码/事实执行。
"""
import json
import os
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv():
    """只补未设置的变量，不覆盖真实环境变量。"""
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

DEFAULT_BASE_URL = 'https://api.siliconflow.cn/v1'
DEFAULT_MODEL = 'Qwen/Qwen2.5-7B-Instruct'


class LLMError(RuntimeError):
    pass


class FakeLLM:
    """测试/离线用：按调用方给的固定响应返回，完全不联网。"""

    name = 'fake'

    def __init__(self, response=''):
        self.response = response
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        if callable(self.response):
            return self.response(messages, **kwargs)
        return self.response


class SiliconFlowLLM:
    name = 'siliconflow'

    def __init__(self, model=None, api_key=None, base_url=None, timeout=30):
        self.model = model or os.environ.get('LLM_MODEL', DEFAULT_MODEL)
        self.api_key = api_key or os.environ.get('SILICONFLOW_API_KEY', '')
        self.base_url = (base_url or os.environ.get('LLM_BASE_URL', DEFAULT_BASE_URL)).rstrip('/')
        self.timeout = timeout
        if not self.api_key:
            raise LLMError('未配置 SILICONFLOW_API_KEY')

    def chat(self, messages, temperature=0.1, max_tokens=2000, **kwargs):
        body = dict(model=self.model, messages=messages, temperature=temperature, max_tokens=max_tokens)
        if kwargs.get("json_mode") and self.name == "deepseek":
            body["response_format"] = {"type":"json_object"}
            if self.model.startswith("deepseek-v4"):
                body["thinking"] = {"type":"disabled"}
        if not hasattr(self, "receipts"):
            self.receipts = []
        receipt = dict(provider=self.name,requested=self.model)
        self.receipts.append(receipt)
        try:
            resp = requests.post(
                f'{self.base_url}/chat/completions',
                headers={'Authorization': f'Bearer {self.api_key}',
                         'Content-Type': 'application/json'},
                json=body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LLMError(f'LLM 请求失败：{exc}') from exc
        receipt["status"] = resp.status_code
        if resp.status_code == 401:
            raise LLMError('LLM 鉴权失败（检查 API Key）')
        if resp.status_code >= 400:
            raise LLMError(f'LLM HTTP {resp.status_code}：{resp.text[:300]}')
        try:
            data = resp.json()
            choice = data['choices'][0]
            receipt.update(model=data.get("model"),usage=data.get("usage"),finish=choice.get("finish_reason"))
            content = choice["message"]["content"]
            if not isinstance(content,str):
                raise LLMError("模型没有返回文本")
            return content
        except (ValueError, KeyError, IndexError) as exc:
            raise LLMError(f'LLM 响应格式异常：{exc}') from exc


class DeepSeekLLM(SiliconFlowLLM):
    """DeepSeek OpenAI 兼容接口：https://api.deepseek.com/chat/completions。"""

    name = 'deepseek'

    def __init__(self, model=None, api_key=None, base_url=None, timeout=40):
        self.model = model or os.environ.get('DEEPSEEK_MODEL', 'deepseek-chat')
        self.api_key = api_key or os.environ.get('DEEPSEEK_API_KEY', '')
        self.base_url = (base_url or os.environ.get('DEEPSEEK_BASE_URL',
                                                    'https://api.deepseek.com')).rstrip('/')
        self.timeout = timeout
        if not self.api_key:
            raise LLMError('未配置 DEEPSEEK_API_KEY')


def get_llm(provider=None):
    """按配置返回 LLM 客户端；不可用时返回 None（调用方回退确定性逻辑）。"""
    provider = (provider or os.environ.get('LLM_PROVIDER', 'none')).strip().lower()
    if provider in ('', 'none', 'deterministic', 'off'):
        return None
    if provider == 'fake':
        return FakeLLM(os.environ.get('LLM_FAKE_RESPONSE', ''))
    if provider == 'siliconflow':
        try:
            return SiliconFlowLLM()
        except LLMError:
            return None
    if provider == 'deepseek':
        try:
            return DeepSeekLLM()
        except LLMError:
            return None
    raise LLMError(f'未知的 LLM_PROVIDER：{provider!r}（可选 none / fake / siliconflow / deepseek）')
