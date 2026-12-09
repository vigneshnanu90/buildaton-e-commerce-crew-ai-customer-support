"""Token savings: plain order-status questions skip the LLM, and the model reads trimmed order data."""

import json

import pytest

from app.agents import rules_router
from app.agents.tools import for_model, get_order, list_my_orders
from app.config import get_settings
from app.schemas.chat import ChatRequest


def req(message):
    return ChatRequest(conversation_id="tok", message=message)


@pytest.mark.parametrize("message", ["Where is order NV558721?", "where's my order NV558721", "Track NV558721 please",
                                     "Status of order #NV558721"])
def test_plain_status_question_is_answered_without_llm(client, message):
    res = rules_router.quick_order_status(req(message))
    assert res and res.attachments[0].order.order_id == "NV558721"
    assert res.route == ["managing_agent", "order_agent"] and res.usage is None


@pytest.mark.parametrize("message", ["Return order NV558721", "Cancel NV558721", "What's the tracking number of NV558721?",
                                     "Where is my order?", "Where is order NV000000?", "Compare NV558721 and NV549870",
                                     "Where is order NV558721? it's damaged"])
def test_anything_more_goes_to_the_agents(client, message):
    assert rules_router.quick_order_status(req(message)) is None


def test_quick_answer_is_used_in_agents_mode_and_kept_in_history(client, monkeypatch):
    from app.agents.runner import conversations

    monkeypatch.setattr(get_settings(), "chat_engine", "agents")

    async def no_llm(*a, **k):
        raise AssertionError("the LLM must not be called")
    monkeypatch.setattr("app.agents.runner.run_chat", no_llm)
    res = client.post("/api/chat", json={"conversation_id": "q1", "message": "Where is order NV558721?"}).json()
    assert res["intent"] == "order_status_fast" and res["agent"] == "order"
    history = next(list(v) for k, v in conversations._data.items() if k == "q1")
    assert history[0] == ("user", "Where is order NV558721?")


def test_model_reads_a_trimmed_order(client):
    full = json.loads(get_order("NV558721"))
    trimmed = json.loads(for_model(get_order("NV558721")))
    assert "timeline" not in trimmed and "product_image" not in trimmed and "customer_email" not in trimmed
    assert trimmed["status"] == full["status"] and trimmed["customer_can"] == full["customer_can"]
    assert trimmed["history"] and all(":" in h for h in trimmed["history"])
    many = list_my_orders()
    assert len(for_model(many)) < len(many) / 2
    assert for_model('{"error": "x"}') == '{"error": "x"}'


# ---- sample dates follow today ------------------------------------------------------------------

def test_sample_orders_move_forward_with_today(client, monkeypatch):
    from datetime import timedelta

    from app import sample_dates
    from app.services import orders_service
    from app.utils import is_overdue

    before = orders_service.get_order("NV558721")
    monkeypatch.setattr(get_settings(), "sample_dates_follow_today", True)
    assert sample_dates.refresh(sample_dates.SAMPLE_DAY + timedelta(days=2)) == 2
    after = orders_service.get_order("NV558721")
    assert after.eta.startswith("2026-12-09") and before.eta.startswith("2026-12-07")
    assert [e.at[:10] for e in after.timeline if e.at][0] == "2026-12-04"  # timeline moved too
    assert not is_overdue(after.status, after.eta, sample_dates.SAMPLE_DAY + timedelta(days=2))
    assert sample_dates.refresh(sample_dates.SAMPLE_DAY + timedelta(days=2)) == 0  # once per day


def test_overdue_order_is_called_late(client):
    from datetime import date

    from app.utils import is_overdue
    assert is_overdue("out_for_delivery", "2026-12-07T20:00:00Z", date(2026, 12, 8))
    assert not is_overdue("delivered", "2026-12-07T20:00:00Z", date(2026, 12, 8))
    assert not is_overdue("shipped", "2026-12-08T20:00:00Z", date(2026, 12, 8))
