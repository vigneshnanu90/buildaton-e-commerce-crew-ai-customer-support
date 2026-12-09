"""The CrewAI flow end to end, with a scripted model instead of OpenAI.

ScriptedLLM returns the given responses in order, whichever agent asks, so each test scripts the
whole run: Managing Agent handoff -> specialist tool call(s) -> specialist reply.
Real CrewAI agents, crews and flow, real handoffs, real tools, real xlsx files (in a temp folder).
"""

import asyncio
import json
from typing import Any

from crewai.llms.base_llm import BaseLLM
from pydantic import PrivateAttr

from app.agents.runner import conversations, run_chat
from app.schemas.chat import ChatRequest


class ScriptedLLM(BaseLLM):
    """Plays back a script: a list of tool calls (CrewAI native tool-call format) or a final text."""

    _script: list[Any] = PrivateAttr(default_factory=list)
    calls: list[list[dict]] = []  # the messages of every call, for assertions

    def __init__(self, script: list[Any], **kwargs: Any):
        super().__init__(model="scripted", **kwargs)
        self._script = list(script)
        self.calls = []

    def supports_function_calling(self) -> bool:
        return True

    def call(self, messages, tools=None, callbacks=None, available_functions=None,
             from_task=None, from_agent=None, response_model=None):
        self.calls.append(messages if isinstance(messages, list) else [{"role": "user", "content": messages}])
        if not self._script:
            raise AssertionError("ScriptedLLM: the script ran out of responses")
        # every call costs 100 prompt + 10 completion tokens, counted the way the real OpenAI client does
        self._track_token_usage_internal({"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110})
        return self._script.pop(0)

    async def acall(self, *args, **kwargs):
        return self.call(*args, **kwargs)


def call(name: str, **args) -> list[dict]:
    return [{"id": f"call_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]


def text(content: str) -> str:
    return content


def run(message: str, script: list, conversation_id: str = "t1"):
    llm = ScriptedLLM(script)
    return asyncio.run(run_chat(ChatRequest(conversation_id=conversation_id, message=message), llm=llm))


def test_order_question_routes_to_order_agent(client):
    res = run("Where is order NV558721?", [
        call("transfer_to_order_agent"),
        call("get_order", order_id="NV558721"),
        text("Your Travel Backpack (#NV558721) is out for delivery and should arrive Monday, Dec 7."),
    ])
    assert res.engine == "agents"
    assert res.route == ["managing_agent", "order_agent"]
    assert (res.agent, res.tool, res.intent) == ("order", "orders_xlsx", "get_order")
    assert res.attachments[0].type == "order" and res.attachments[0].order.order_id == "NV558721"
    assert "out for delivery" in res.reply


def test_add_to_cart_appends_to_xlsx(client):
    res = run("Add a power bank to my cart", [
        call("transfer_to_order_agent"),
        call("add_to_cart", product="power bank", quantity=1),
        text("Added the USB-C Power Bank. Your subtotal is $100.49."),
    ])
    assert res.tool == "cart" and res.attachments[0].type == "cart"
    assert any(i["product_id"] == "P-3002" for i in client.get("/api/cart").json()["items"])


def test_policy_question_routes_to_support_agent(client):
    res = run("How long do refunds take?", [
        call("transfer_to_support_agent"),
        call("search_faqs", query="refund"),
        text("Refunds go back to your original payment method within 5-7 business days after we receive the return."),
    ])
    assert res.route == ["managing_agent", "support_agent"]
    assert (res.agent, res.tool) == ("support", "faq_docs")
    assert res.attachments[0].type == "faq"


def test_escalation_shows_form(client):
    res = run("I want to talk to a person about NV549870", [
        call("transfer_to_support_agent"),
        call("show_escalation_form", order_id="NV549870"),
        text("I've opened a form for our support team. Check it and press send."),
    ])
    assert res.tool == "gmail_escalation"
    assert res.attachments[0].type == "escalation_form" and res.attachments[0].order_id == "NV549870"


def test_tool_error_is_explained_not_raised(client):
    res = run("Cancel order NV558721", [
        call("transfer_to_order_agent"),
        call("cancel_order", order_id="NV558721"),
        text("That order has already shipped, so it can't be cancelled. You can start a return once it arrives."),
    ])
    assert res.agent == "order" and res.attachments == []
    assert client.get("/api/orders/NV558721").json()["status"] == "out_for_delivery"


def test_smalltalk_answered_by_managing_agent(client):
    res = run("hi!", [text("Hi Alex! I can track orders, manage your cart, answer policy questions or get you a human.")])
    assert (res.agent, res.tool, res.route) == ("managing", "router", ["managing_agent"])


def test_history_is_kept_per_conversation(client):
    run("hi!", [text("Hi Alex!")], conversation_id="hist")
    history = asyncio.run(conversations.get("hist"))
    assert history == [("user", "hi!"), ("assistant", "Hi Alex!")]


def test_second_turn_with_history_still_starts_at_managing(client):
    run("Where is order NV558721?", [call("transfer_to_order_agent"), call("get_order", order_id="NV558721"),
                                     text("It's out for delivery.")], conversation_id="two")
    res = run("And what's your return policy?", [
        call("transfer_to_support_agent"), call("search_faqs", query="return policy"),
        text("You can return items within 30 days of delivery."),
    ], conversation_id="two")
    assert res.route == ["managing_agent", "support_agent"] and res.agent == "support"
    assert len(asyncio.run(conversations.get("two"))) == 4


def test_relative_day():
    from datetime import date

    from app.utils import relative_day
    today = date(2026, 12, 6)
    assert relative_day("2026-12-07T20:00:00Z", today) == "Mon, Dec 7 (tomorrow)"
    assert relative_day("2026-12-06T08:00:00Z", today) == "Sun, Dec 6 (today)"
    assert relative_day("2026-12-10T20:00:00Z", today) == "Thu, Dec 10 (in 4 days)"
    assert relative_day(None, today) is None


def test_order_tool_gives_dates_and_allowed_actions(client):
    from app.agents.tools import get_order
    shipped = json.loads(get_order("NV558721"))
    assert shipped["eta_text"].startswith("Mon, Dec 7")
    assert "change the shipping address" in shipped["customer_cannot"]
    assert any("reroute" in step for step in shipped["customer_can"])
    open_order = json.loads(get_order("NV549870"))
    assert "cancel the order" in open_order["customer_can"]
    delivered = json.loads(get_order("NV553104"))
    assert delivered["delivered_text"].startswith("Sat, Nov 28")


def test_conflict_errors_name_the_next_step(client):
    r = client.put("/api/orders/NV558721", json={"shipping_address": "Elsewhere"})
    assert r.status_code == 409 and "reroute" in r.json()["detail"]
    r = client.delete("/api/orders/NV558721")
    assert r.status_code == 409 and "start a return" in r.json()["detail"]


def test_find_orders_searches_the_workbook(client):
    res = run("What's the tracking number for my fitness watch?", [
        call("transfer_to_order_agent"),
        call("find_orders", query="fitness watch"),
        text("Your Smart Fitness Watch (#NV561230) shipped with DHL, tracking number 4930229107."),
    ])
    assert (res.agent, res.tool, res.intent) == ("order", "orders_xlsx", "find_orders")
    order = res.attachments[0].order
    assert order.order_id == "NV561230" and order.tracking_number == "4930229107" and order.payment_status == "paid"


def test_delete_order_waits_for_confirm_then_hides_the_order(client):
    from openpyxl import load_workbook

    from app.config import get_settings

    res = run("Please delete order NV512985 from my order history", [
        call("transfer_to_order_agent"),
        call("delete_order", order_id="NV512985"),
        text("Press Confirm on the card to delete order NV512985 from your order history."),
    ])
    assert res.intent == "delete_order"
    [card] = res.attachments
    assert card.type == "confirm_action" and card.action.status == "pending" and card.order.order_id == "NV512985"
    assert client.get("/api/orders/NV512985").status_code == 200  # nothing changed yet

    done = client.post(f"/api/actions/{card.action.action_id}/confirm").json()
    assert done["action"]["status"] == "confirmed" and done["order"] is None
    assert client.get("/api/orders/NV512985").status_code == 404
    # soft delete: the rows stay in the workbook for the record, marked deleted
    wb = load_workbook(get_settings().orders_path)
    header = [c.value for c in wb["orders"][1]]
    row = next(r for r in wb["orders"].iter_rows(min_row=2, values_only=True) if r[0] == "NV512985")
    assert row[header.index("deleted_at")]
    assert any(r[0] == "NV512985" for r in wb["order_events"].iter_rows(min_row=2, values_only=True))


def test_cart_add_appends_row_and_remove_deletes_it(client):
    from openpyxl import load_workbook

    from app.config import get_settings

    def cart_rows():
        wb = load_workbook(get_settings().cart_path)
        return [r for r in wb["cart"].iter_rows(min_row=2, values_only=True)], \
            [r for r in wb["cart_log"].iter_rows(min_row=2, values_only=True)]

    rows, log = cart_rows()
    run("add the yoga mat to my cart", [call("transfer_to_order_agent"), call("add_to_cart", product="yoga mat"),
                                        text("Added the Yoga Mat.")], conversation_id="c1")
    added, log_after_add = cart_rows()
    assert len(added) == len(rows) + 1 and added[-1][1] == "P-1008"  # appended as the last row
    run("remove the yoga mat", [call("transfer_to_order_agent"), call("remove_from_cart", item="yoga mat"),
                                text("Removed the Yoga Mat.")], conversation_id="c2")
    removed, log_after_remove = cart_rows()
    assert all(r[1] != "P-1008" for r in removed) and len(removed) == len(rows)
    assert [r[1] for r in log_after_remove[-2:]] == ["add", "remove"]  # history keeps both


def test_list_cards_follow_the_reply(client):
    res = run("Where's my order?", [
        call("transfer_to_order_agent"),
        call("list_my_orders"),
        text("Your Travel Backpack (#NV558721) is out for delivery and arrives Mon, Dec 7 (tomorrow)."),
    ])
    assert [a.order.order_id for a in res.attachments] == ["NV558721"]


# The reply live E2E run #4 got for "Where's my order?": it names a second order, against the prompt.
TWO_ORDER_REPLY = ("Your Travel Backpack order (NV558721) is currently out for delivery but running late. "
                   "You also have your Bluetooth Speaker order shipping today and other orders in different stages.")


def test_my_order_shows_only_the_order_furthest_along(client):
    res = run("Where's my order?", [call("transfer_to_order_agent"), call("list_my_orders"), text(TWO_ORDER_REPLY)])
    assert [a.order.order_id for a in res.attachments] == ["NV558721"]
    assert "Bluetooth Speaker" in res.reply  # the reply itself is untouched


def test_my_orders_plural_still_shows_the_orders_the_reply_names(client):
    res = run("Show my orders", [call("transfer_to_order_agent"), call("list_my_orders"), text(TWO_ORDER_REPLY)])
    assert [a.order.order_id for a in res.attachments] == ["NV558721", "NV547812"]


def test_confirm_card_replaces_the_order_card(client):
    res = run("delete order NV512985", [
        call("transfer_to_order_agent"),
        call("get_order", order_id="NV512985"),
        call("delete_order", order_id="NV512985"),
        text("Press Confirm on the card to delete order NV512985."),
    ])
    assert [a.type for a in res.attachments] == ["confirm_action"]


def _ping_pong(n: int) -> list:
    """Agents that keep handing the customer to each other and never answer."""
    return [call("transfer_to_order_agent")] + [call("transfer_to_support_agent"), call("transfer_to_order_agent")] * n


def test_agents_handing_off_forever_stop_at_the_turn_cap(client):
    from app.config import get_settings
    llm = ScriptedLLM(_ping_pong(10))
    res = asyncio.run(run_chat(ChatRequest(conversation_id="cap", message="which of you can help with this odd thing?"), llm=llm))
    cap = get_settings().agent_max_turns
    assert len(llm.calls) == cap  # one model call per turn, then the flow stops
    assert len(res.route) == cap and res.route[0] == "managing_agent"
    assert "couldn't finish" in res.reply and "human" in res.reply  # a safe reply, never an error
    assert res.usage is not None and res.usage.llm_calls == cap


def test_turn_cap_follows_the_setting(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "agent_max_turns", 3)
    llm = ScriptedLLM(_ping_pong(10))
    res = asyncio.run(run_chat(ChatRequest(conversation_id="cap3", message="which of you can help with this odd thing?"), llm=llm))
    assert len(llm.calls) == 3 and res.route == ["managing_agent", "order_agent", "support_agent"]
