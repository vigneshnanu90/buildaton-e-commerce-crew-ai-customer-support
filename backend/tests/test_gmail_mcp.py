"""Escalation email through a Gmail MCP server (GMAIL_TRANSPORT=mcp).

The app starts tests/fake_gmail_mcp.py as a real stdio MCP server, lists its tools and calls send_email,
the same way it drives a real Gmail MCP server. The fake writes the emails to a file instead of sending.
"""

import json
import sys
from pathlib import Path

import pytest

from app.config import get_settings

FAKE = Path(__file__).with_name("fake_gmail_mcp.py")
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
TICKET = {"name": "Vignesh", "email": "vignesh@example.com", "subject": "Package late",
          "message": "My parcel is three days late", "order_id": "NV558721"}


@pytest.fixture()
def outbox(client, tmp_path, monkeypatch):
    """Escalations go through the fake Gmail MCP server; returns the file it writes the emails to."""
    path = tmp_path / "outbox.jsonl"
    monkeypatch.setenv("FAKE_GMAIL_OUTBOX", str(path))
    s = get_settings()
    monkeypatch.setattr(s, "gmail_transport", "mcp")
    monkeypatch.setattr(s, "support_inbox", "support@novashop.example")
    # forward slashes: the command is split like a POSIX shell line on every OS
    monkeypatch.setattr(s, "gmail_mcp_command", f'"{Path(sys.executable).as_posix()}" "{FAKE.as_posix()}"')
    return path


def _sent(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_escalation_is_sent_through_the_gmail_mcp_server(client, outbox):
    assert client.get("/api/health").json()["gmail"] == "on (mcp)"
    t = client.post("/api/escalations", json=TICKET).json()
    assert t["status"] == "sent"
    [mail] = _sent(outbox)
    assert mail["to"] == ["support@novashop.example"]
    assert mail["subject"] == f"[{t['ticket_id']}] Package late"
    assert "Vignesh <vignesh@example.com>" in mail["body"] and "Order: NV558721" in mail["body"]
    assert "three days late" in mail["body"] and mail["attachments"] == []
    assert mail["write_tools"] == "true"  # the default server hides send_email without it


def test_chat_attachment_goes_to_the_mcp_server_as_a_file_path(client, outbox):
    att = client.post("/api/attachments", files={"file": ("broken-mug.jpg", JPG)}, data={"conversation_id": "dmg"}).json()
    t = client.post("/api/escalations", json={**TICKET, "order_id": None, "subject": "Broken mug",
                                              "conversation_id": "dmg"}).json()
    assert t["status"] == "sent" and t["attachments"] == ["broken-mug.jpg"]
    [mail] = _sent(outbox)
    [f] = mail["attachments"]
    assert Path(f["path"]).is_absolute() and f["size"] == len(JPG) and att["attachment_id"]
    assert "broken-mug.jpg" in mail["body"]


def test_agent_tool_escalation_uses_the_mcp_server(client, outbox):
    from app.agents.tools.support import escalate_to_human

    out = escalate_to_human("Refund missing", "Refund for NV542095 hasn't arrived", order_id="NV542095")
    assert "ESC-" in out
    [mail] = _sent(outbox)
    assert "Refund missing" in mail["subject"] and "NV542095" in mail["body"]


def test_tool_error_keeps_the_ticket_queued_with_the_reason(client, outbox, monkeypatch):
    monkeypatch.setenv("FAKE_GMAIL_FAIL", "1")
    t = client.post("/api/escalations", json=TICKET).json()
    assert t["status"] == "queued" and _sent(outbox) == []
    from app.storage.stores import escalations_store
    with escalations_store().transaction() as tx:
        [row] = tx.table("tickets").find(ticket_id=t["ticket_id"])
    assert "gmail.send" in row["error"]


def test_missing_tool_or_server_keeps_the_ticket_queued(client, outbox, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "gmail_mcp_tool", "send_message")
    t = client.post("/api/escalations", json=TICKET).json()
    assert t["status"] == "queued"
    monkeypatch.setattr(s, "gmail_mcp_tool", "send_email")
    monkeypatch.setattr(s, "gmail_mcp_command", "no-such-gmail-mcp-server-xyz")
    t2 = client.post("/api/escalations", json={**TICKET, "order_id": "NV553104"}).json()
    assert t2["status"] == "queued" and _sent(outbox) == []


def test_without_an_inbox_no_email_is_attempted(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "gmail_transport", "mcp")
    monkeypatch.setattr(s, "gmail_mcp_command", "no-such-gmail-mcp-server-xyz")
    assert not s.gmail_enabled  # no SUPPORT_INBOX and no GMAIL_USER
    assert client.get("/api/health").json()["gmail"].startswith("off")
    assert client.post("/api/escalations", json=TICKET).json()["status"] == "queued"
