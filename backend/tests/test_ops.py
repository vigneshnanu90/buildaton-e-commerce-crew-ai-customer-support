"""ops/alerts.yml only uses metrics the API really exports, and every runbook link has a section."""

import re
from pathlib import Path

import yaml

from app import metrics

OPS = Path(__file__).resolve().parents[2] / "ops"


def _rules() -> list[dict]:
    return [r for g in yaml.safe_load((OPS / "alerts.yml").read_text(encoding="utf-8"))["groups"] for r in g["rules"]]


def test_alerts_use_exported_metrics(client):
    metrics.reset()
    client.post("/api/chat", json={"conversation_id": "ops", "message": "Where is my order NV558721?"})
    body = client.get("/metrics").text
    exported = set(re.findall(r"^# TYPE (\w+)", body, re.M))
    exported |= {f"{name}_bucket" for name in exported}
    for rule in _rules():
        used = set(re.findall(r"\bnovashop_\w+", rule["expr"]))
        assert used <= exported, (rule["alert"], used - exported)


def test_every_alert_has_a_runbook_section():
    runbook = (OPS / "RUNBOOK.md").read_text(encoding="utf-8")
    sections = set(re.findall(r"^### ([\w-]+)$", runbook, re.M))
    for rule in _rules():
        assert {"summary", "runbook"} <= set(rule["annotations"]), rule["alert"]
        anchor = rule["annotations"]["runbook"].split("#")[1]
        assert anchor in sections, (rule["alert"], anchor)
        assert rule["labels"]["severity"] in {"page", "warn", "info"}
