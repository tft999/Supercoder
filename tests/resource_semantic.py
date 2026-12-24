"""Opt-in acceptance check with a pre-cached BGE model. No cloud calls."""

import sys
import time
from tempfile import TemporaryDirectory
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
import resource_discovery as discovery


def check(root):
    run.team(root)
    discovery.warmup()
    deadline = time.monotonic() + 75
    while discovery._state == "warming" and time.monotonic() < deadline:
        time.sleep(0.2)
    samples = [
        "编码规范 团队命名约定、缩进和注释格式",
        "车载信号边界测试",
        "退款接口幂等性",
    ]
    # Call the dense path directly, without vocabulary expansion, lexical overlap or project signals.
    vectors, mode = discovery.similarity("代码风格", samples)
    assert mode == "hybrid", (
        "需要已缓存的 BAAI/bge-small-zh-v1.5 和 sentence-transformers"
    )
    assert vectors.argmax() == 0 and vectors[0] >= 0.55, vectors
    repeated, _ = discovery.similarity("代码风格", samples)
    assert max(abs(repeated - vectors)) < 0.001
    print("PASS real local vectors and cached ranking", vectors.round(3))


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
