"""Hardening that leaves the chat flow unchanged: timeouts, upload clean-up, download headers, rate
limits, request IDs, health checks, token usage and the optional moderation check."""

import asyncio
import time
from datetime import timedelta

import pytest

from app.config import get_settings
from tests.test_agents import ScriptedLLM, call, run, text

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class SlowLLM(ScriptedLLM):
    """An LLM call that never comes back in time."""

    def call(self, *args, **kwargs):
        time.sleep(1.5)
        return "too late"

    async def acall(self, *args, **kwargs):
        await asyncio.sleep(1.5)
        return "too late"


# ---- timeouts ------------------------------------------------------------------------------------

def test_a_hung_llm_falls_back_to_the_keyword_router(client, monkeypatch):
    from app.agents import runner

    s = get_settings()
    monkeypatch.setattr(s, "chat_engine", "auto")
    monkeypatch.setattr(s, "openai_api_key", "sk-test")
    monkeypatch.setattr(s, "chat_timeout_s", 0.3)
    monkeypatch.setattr(runner, "get_llm", lambda: SlowLLM([]))
    runner.SupportFlow(SlowLLM([]))  # CrewAI's one-off start-up (seconds) is not what this test times
    started = time.perf_counter()
    r = client.post("/api/chat", json={"conversation_id": "slow", "message": "Where is my order NV558721?"})
    assert r.status_code == 200
    assert time.perf_counter() - started < 1.4               # didn't wait for the LLM
    body = r.json()
    assert body["engine"] == "rules" and body["tool"] == "orders_xlsx"


def test_llm_is_built_with_a_request_timeout(monkeypatch):
    from app.agents import runner

    monkeypatch.setattr(get_settings(), "openai_api_key", "sk-test")
    monkeypatch.setattr(get_settings(), "openai_timeout_s", 12)
    runner.get_llm.cache_clear()
    try:
        assert runner.get_llm().timeout == 12
    finally:
        runner.get_llm.cache_clear()


# ---- uploads: clean-up and download headers --------------------------------------------------------

def _upload(client, conversation_id="up"):
    r = client.post("/api/attachments", files={"file": ("d.png", PNG)}, data={"conversation_id": conversation_id})
    assert r.status_code == 201
    return r.json()["attachment_id"]


def _age(attachment_id: str, hours: int) -> None:
    from app.storage.stores import escalations_store
    from app.utils import now_iso

    with escalations_store().transaction() as tx:
        tx.table("attachments").update({"attachment_id": attachment_id}, {"created_at": now_iso(timedelta(hours=-hours))})


def test_old_unsent_uploads_are_purged_and_sent_ones_kept(client):
    from app.services import upload_service

    old, fresh, sent = _upload(client), _upload(client), _upload(client, "esc")
    client.post("/api/escalations", json={"name": "Vignesh", "email": "vignesh@example.com", "subject": "Broken lamp",
                                          "message": "It arrived broken", "attachment_ids": [sent]})
    for a in (old, sent):
        _age(a, 72)
    assert upload_service.purge_unsent() == 1
    assert client.get(f"/api/attachments/{old}").status_code == 404
    assert client.get(f"/api/attachments/{fresh}").status_code == 200
    assert client.get(f"/api/attachments/{sent}").status_code == 200  # proof for a ticket is never deleted
    assert len(list(get_settings().uploads_dir.iterdir())) == 2


def test_purge_can_be_switched_off(client):
    from app.services import upload_service

    _age(_upload(client), 1000)
    assert upload_service.purge_unsent(0) == 0


def test_download_is_never_sniffed_or_shown_inline(client):
    r = client.get(f"/api/attachments/{_upload(client)}")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["content-type"] == "image/png"


# ---- rate limits and request IDs --------------------------------------------------------------------

def test_chat_is_rate_limited_per_client(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_chat_per_min", 3)
    msg = {"conversation_id": "rl", "message": "hi"}
    codes = [client.post("/api/chat", json=msg).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    r = client.post("/api/chat", json=msg)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1 and "Too many messages" in r.json()["detail"]
    assert client.get("/api/orders").status_code == 200  # only chat is limited


def test_uploads_are_rate_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_uploads_per_min", 1)
    assert client.post("/api/attachments", files={"file": ("a.png", PNG)}).status_code == 201
    assert client.post("/api/attachments", files={"file": ("b.png", PNG)}).status_code == 429


def test_every_response_has_a_request_id(client):
    assert len(client.get("/health").headers["x-request-id"]) >= 8
    assert client.get("/api/orders", headers={"X-Request-ID": "trace-123"}).headers["x-request-id"] == "trace-123"


def test_each_chat_logs_one_summary_line_without_the_message(client, caplog):
    caplog.set_level("INFO", logger="app.services.chat_service")
    client.post("/api/chat", json={"conversation_id": "lg", "message": "Where is my order NV558721?"},
                headers={"X-Request-ID": "req-42"})
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("chat ")]
    assert len(lines) == 1
    assert "request_id=req-42" in lines[0] and "engine=rules" in lines[0]
    assert "NV558721" not in lines[0]                         # message text (may hold PII) is not logged


# ---- health -------------------------------------------------------------------------------------------

def test_health_reports_each_dependency(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"orders.xlsx", "cart.xlsx", "escalations.xlsx", "safety_log.xlsx", "faq_index"}
    assert body["chat_engine"] == "rules" and body["gmail"].startswith("off") and body["faq"]["indexed"] > 0


def test_health_is_degraded_when_a_workbook_is_unreadable(client):
    (get_settings().resolved_data_dir / "cart.xlsx").write_bytes(b"not a workbook")
    body = client.get("/api/health").json()
    assert body["status"] == "degraded" and body["checks"]["cart.xlsx"].startswith("error")
    assert body["checks"]["orders.xlsx"] == "ok"


# ---- token usage --------------------------------------------------------------------------------------

def test_agent_replies_report_token_usage(client):
    res = run("Where is order NV558721?", [
        call("transfer_to_order_agent"), call("get_order", order_id="NV558721"), text("It's on the way."),
    ])
    assert res.usage is not None
    assert (res.usage.llm_calls, res.usage.prompt_tokens, res.usage.total_tokens) == (3, 300, 330)


class SlowScriptedLLM(ScriptedLLM):
    """Replies after a pause, so two messages' LLM calls overlap."""

    def call(self, *args, **kwargs):
        time.sleep(0.3)
        return super().call(*args, **kwargs)

    async def acall(self, *args, **kwargs):
        await asyncio.sleep(0.3)
        return super().call(*args, **kwargs)


def test_concurrent_replies_count_only_their_own_tokens(client):
    """The LLM client is shared by all requests: one message's usage mustn't include another's calls."""
    from app.agents.runner import run_chat
    from app.schemas.chat import ChatRequest

    llm = SlowScriptedLLM([text("Hello!"), text("Hi there!"), text("Hey!")])

    async def both():
        return await asyncio.gather(*(run_chat(ChatRequest(conversation_id=f"c{i}", message="hi"), llm=llm)
                                      for i in range(3)))
    for res in asyncio.run(both()):
        assert res.usage is not None and (res.usage.llm_calls, res.usage.total_tokens) == (1, 110)


def test_rules_replies_have_no_usage(client):
    assert client.post("/api/chat", json={"conversation_id": "u", "message": "hi"}).json()["usage"] is None


# ---- optional moderation --------------------------------------------------------------------------------

class _Result:
    def __init__(self, flagged: bool):
        self.flagged = flagged
        self.categories = type("C", (), {"model_dump": lambda self, by_alias=True: {"harassment/threatening": flagged}})()


def _fake_openai(flagged: bool | None):
    class Client:
        def __init__(self, **_):
            self.moderations = self

        def create(self, **_):
            if flagged is None:
                raise TimeoutError("moderation down")
            return type("R", (), {"results": [_Result(flagged)]})()
    return Client


@pytest.mark.parametrize("flagged, refused", [(True, True), (False, False), (None, False)])
def test_moderation_refuses_flagged_messages_and_fails_open(client, monkeypatch, flagged, refused):
    import openai

    s = get_settings()
    monkeypatch.setattr(s, "safety_moderation", True)
    monkeypatch.setattr(s, "openai_api_key", "sk-test")
    monkeypatch.setattr(s, "chat_engine", "rules")
    monkeypatch.setattr(openai, "OpenAI", _fake_openai(flagged))
    body = client.post("/api/chat", json={"conversation_id": "m", "message": "Where is my order?"}).json()
    assert (body["safety"] == "abuse") is refused
    if refused:
        log = client.get("/api/safety/log").json()
        assert log[0]["rule"] == "moderation:harassment/threatening"
