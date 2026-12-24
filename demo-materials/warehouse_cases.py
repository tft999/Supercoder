"""Offline acceptance runner for the fictional Beichen inventory policy."""

import json
import re

CASES = [
    ("充足库存", 100, 10, 5, 20, False, False, "预留"),
    ("恰好售罄", 20, 5, 0, 15, False, False, "预留"),
    ("库存不足", 10, 7, 0, 4, False, False, "拒绝"),
    ("无库存", 0, 0, 0, 1, False, False, "拒绝"),
    ("重复请求", 50, 10, 0, 3, True, False, "返回原单"),
    ("扣除安全库存", 20, 5, 4, 12, False, False, "拒绝"),
    ("特卖保底", 100, 80, 10, 11, False, False, "拒绝"),
    ("过期预留", 30, 3, 0, 5, False, True, "重新核验"),
    ("重复且已售罄", 2, 2, 0, 1, True, False, "返回原单"),
    ("安全库存边界", 16, 3, 3, 10, False, False, "预留"),
    ("过期且重放", 10, 0, 1, 2, True, True, "重新核验"),
    ("安全库存大于余量", 5, 4, 3, 1, False, False, "拒绝"),
]


def decide(body, row):
    match = re.search(r"```json\s*([^\x60]+)```", body or "")
    if not match:
        return "无策略"
    rules = json.loads(match.group(1))
    _, stock, held, buffer, qty, duplicate, expired, _ = row
    if expired and rules.get("check_expiry"):
        return "重新核验"
    if duplicate and rules.get("deduplicate"):
        return "返回原单"
    free = stock - held - (buffer if rules.get("protect_buffer") else 0)
    return "预留" if qty <= free else "拒绝"


def evaluate(body, case):
    row = next(x for x in CASES if x[0] == case)
    return decide(body, row) == row[-1]
