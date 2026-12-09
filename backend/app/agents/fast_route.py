"""Fast routing: the Managing Agent's handoff decided by rules for messages whose specialist is obvious.

The Managing Agent spends one LLM call (about a second) on every message only to call a transfer
tool. For an unmistakable message that call always picks the same specialist, so it is skipped:

    order ID, "my order(s)", "my cart", add to / remove from the cart     -> Order Agent
    a person / human / real agent, "email your support team", or
    "... policy" (no order ID)                                             -> Support Agent
    a damaged, broken, wrong or missing item (not a cart change)          -> Support Agent

Anything else goes to the Managing Agent's LLM as before: greetings and small talk, off-topic
questions, follow-ups ("remove it"), general how-to questions, complaints, and mixed messages that
match both lists ("refund policy for order NV…"). The run still shows Managing -> specialist (the
Managing Agent's turn and handoff are logged as usual), only without the LLM call.
"""

import re

from .crew.prompts import ORDER, SUPPORT

_HUMAN = re.compile(r"\b(human|real person|a person|someone real|real agent|live agent|"
                    r"(talk|speak|chat) (to|with) (a|an|someone|somebody|your|the) (person|human|agent|staff|team|manager)|"
                    r"(email|e-mail|contact|message|write to|reach|escalate (it |this )?to) (your |the )?"
                    r"(support|customer service|customer care|help ?desk)( team| staff| desk)?)\b")
_POLICY = re.compile(r"\bpolic(y|ies)\b")
_ORDER_ID = re.compile(r"\bNV\d{6}\b", re.IGNORECASE)
_MINE = re.compile(r"\bmy (order|orders|package|parcel|cart|basket|shopping cart)\b")
_CART_ACTION = re.compile(r"\b(add|put)\b.+\b(to|in|into) (my|the) (cart|basket)\b|"
                          r"\b(remove|delete|take)\b.+\b(from|out of) (my|the) (cart|basket)\b")
# general questions the Support Agent answers even when they say "my order" ("how do refunds work
# for my order?"): left to the Managing Agent's judgement
_GENERAL = re.compile(r"\b(refund|refunds|return|returns|warranty|exchange|how do|how does|how long|"
                      r"what does .+ mean|payment methods?|password|account)\b")


# a damaged, broken, wrong or missing item: returns policy and an escalation, so the Support Agent
# (eval/AGENTS.md: "my parcel came broken" went to the Order Agent through "my parcel")
_DAMAGE = re.compile(r"\b(broken|damaged|defective|faulty|cracked|smashed|shattered|torn|leaking|dented|"
                     r"(stopped|not|isn't|doesn't|won't) work(ing|s)?|wrong (item|size|colou?r|product|order)|"
                     r"missing (part|parts|item|items|piece|pieces))\b")


def fast_route(message: str) -> str | None:
    """The specialist for an obvious message, or None to let the Managing Agent's LLM decide."""
    text = " ".join(message.lower().split())
    if _HUMAN.search(text):
        return SUPPORT  # the Managing prompt's rule: a person -> Support, even with an order ID
    if _DAMAGE.search(text) and not _CART_ACTION.search(text):
        return SUPPORT  # returns policy, then the escalation form (Managing prompt: damage -> Support)
    orderish = bool(_ORDER_ID.search(text) or _MINE.search(text) or _CART_ACTION.search(text))
    if orderish and not _GENERAL.search(text) and not _POLICY.search(text):
        return ORDER
    if _POLICY.search(text) and not orderish:
        return SUPPORT
    return None
