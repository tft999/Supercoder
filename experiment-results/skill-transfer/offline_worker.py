"""Deterministic control. C takes precedence over each source."""

import json
import sys

task = json.load(sys.stdin)
quantities = {}
alerts = []
conflicts = []
for source in task["context"]:
    if source.get("base", "confirmed") != "confirmed":
        conflicts.append(source["id"])
for order in task["orders"]:
    net = order["confirmed"] - order["cancelled"] - order["delivered"]
    if net < 0:
        alerts.append(order["id"])
    quantities[order["id"]] = max(0, net)
print(
    json.dumps(
        dict(
            quantities=quantities,
            alerts=alerts,
            conflicts=conflicts,
            tokens=0,
            corrections=0,
        )
    )
)
