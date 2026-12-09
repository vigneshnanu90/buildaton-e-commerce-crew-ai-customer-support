"""Support Agent tools: the FAQ knowledge base (hybrid RAG) and escalation to the human team by Gmail."""

import json
from typing import Literal

from app.config import get_settings
from app.customer import CUSTOMER
from app.schemas.escalations import EscalationRequest
from app.schemas.faqs import FaqCategory, FaqCreate
from app.services import escalation_service, faq_service

from .common import CONVERSATION, _run

NEXT_STEP = {
    "strong": "matches[0] answers it: answer from it, then call record_answer with based_on=\"faq\".",
    "weak": ("Related FAQs only. If matches[0] answers exactly what was asked, answer from it (based_on=\"faq\"). "
             "Otherwise it is a NEW question: answer from general shopping knowledge (based_on="
             "\"general_knowledge\") or, if it needs a NovaShop fact you don't have, use based_on=\"unknown\"."),
    "none": ("NEW question. Answer from general shopping knowledge (based_on=\"general_knowledge\") or, if it "
             "needs a NovaShop fact you don't have, use based_on=\"unknown\"."),
}


def search_faqs(query: str) -> str:
    """Search the store's FAQ knowledge base (vector + keyword search). Pass the customer's question
    in their own words. Returns the closest FAQs with similarity scores and a verdict:
    match = "strong" (answer from it), "weak" (related, maybe not the same question) or "none"."""
    def action():
        matches, embedder = faq_service.semantic_search(query, k=get_settings().rag_top_k)
        label, related = faq_service.verdict(query, matches, embedder)
        return {
            "match": label, "best_score": matches[0].score if matches else 0.0, "embedder": embedder.name,
            "matches": [m.model_dump() for m in related],
            "next_step": NEXT_STEP[label],
        }
    return _run(action)


AnswerBasis = Literal["faq", "general_knowledge", "unknown", "off_topic"]


def record_answer(question: str, answer: str, based_on: AnswerBasis, category: FaqCategory) -> str:
    """Call once for every customer question, after search_faqs and before you reply. It records what your
    answer is based on; general-knowledge answers are added to the FAQ knowledge base (vector store) so
    the next customer gets them from search_faqs.
    based_on: "faq" = a returned FAQ answers it; "general_knowledge" = a general shopping answer that
    contains no NovaShop-specific facts (no prices, fees, time limits, locations or policies not in the
    FAQs); "unknown" = it needs a NovaShop fact you don't have; "off_topic" = not about shopping or the store
    at all (trivia, homework, general facts), which never belongs in the store's FAQ.
    Whether NovaShop offers, has, sells or does something (a discount, a phone line, a store, in-store
    pickup, a product type, price matching) is a NovaShop fact: if no FAQ says so, it is "unknown", never
    "general_knowledge". An answer that says the FAQs don't mention something is "unknown" too.
    question: the customer's question in general form (no names, order IDs or personal data)."""
    if based_on == "faq":
        return json.dumps({"based_on": based_on, "saved": False, "next_step": "Reply with the FAQ answer."})
    if based_on == "off_topic":
        return json.dumps({"based_on": based_on, "saved": False, "next_step": (
            "Don't answer it. Say briefly that you can help with NovaShop orders, the cart, returns, shipping, "
            "payments and products.")})
    if based_on == "unknown":
        return json.dumps({"based_on": based_on, "saved": False, "next_step": (
            "Don't guess. Tell the customer you can't confirm that, then call show_escalation_form so the "
            "support team can answer by email.")})

    def action():
        try:
            result = faq_service.add_learned_faq(FaqCreate(question=question, answer=answer, category=category),
                                                 review=get_settings().learned_faq_review)
        except faq_service.RefusedAnswerError as e:  # personal or order-specific details: never stored
            return {"based_on": based_on, "saved": False, "note": str(e), "next_step": "Reply with your answer."}
        if result.created:
            step = "Reply with your answer."
        elif result.faq.status == "pending":
            step = "The same question is already waiting for review: reply with your answer."
        else:
            step = "An equivalent FAQ already exists: reply with that FAQ's answer."
        return {**result.model_dump(), "based_on": based_on, "saved": result.created, "next_step": step}
    return _run(action)


def show_escalation_form(order_id: str | None = None, reason: str | None = None) -> str:
    """Show the customer a pre-filled form to contact a human agent (sent to support by Gmail).
    Use this when the customer wants a person, is unhappy, or the FAQs can't solve the problem.
    If a ticket for the same order was opened in the last 24 hours, no form is shown: the result has
    existing_ticket, and you tell the customer that ticket is already with the team."""
    existing = escalation_service.find_duplicate(order_id, reason) if order_id else None
    if existing:
        return json.dumps({
            "escalation_form": False, "existing_ticket": existing.model_dump(), "order_id": order_id,
            "status": (f"Not shown: ticket {existing.ticket_id} for order {(order_id or '').upper()} was opened less than "
                       f"{get_settings().escalation_dedupe_hours} hours ago and the team replies by email "
                       f"{existing.expected_response}. Tell the customer that, with the ticket number; a second "
                       "ticket for the same issue isn't allowed. The ticket card is shown under your reply."),
        })
    return json.dumps({
        "escalation_form": True, "order_id": order_id, "reason": reason,
        "status": "Form shown to the customer under your reply. Nothing has been sent yet: the customer reviews "
                  "it and presses Send. The support team then replies by email within 24 hours.",
    })


def escalate_to_human(subject: str, message: str, order_id: str | None = None) -> str:
    """Send the case to the human support team by email right away, on behalf of the customer.
    Use only when the customer explicitly asks you to send it now; otherwise use show_escalation_form.
    Files the customer attached in this chat are emailed with it. A second ticket for the same issue within
    24 hours is refused: the error names the open ticket."""
    user = CUSTOMER
    return _run(lambda: escalation_service.create_escalation(EscalationRequest(
        name=user.name, email=user.email, subject=subject, message=message, order_id=order_id,
        conversation_id=CONVERSATION.get())))
