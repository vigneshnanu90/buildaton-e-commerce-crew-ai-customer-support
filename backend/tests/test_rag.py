"""FAQ RAG: vector search, learning new answers, and keeping the index in sync with the documents.
Uses the offline hash embedder (conftest), so it needs no API key."""

import json

from app.config import get_settings


def test_vector_search_returns_scored_matches_best_first(client):
    hits = client.get("/api/faqs", params={"q": "do you ship to other countries internationally"}).json()
    assert hits[0]["question"] == "Do you ship internationally?"
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_category_filter_applies_to_vector_search(client):
    hits = client.get("/api/faqs", params={"q": "return", "category": "Returns"}).json()
    assert hits and all(h["category"] == "Returns" for h in hits)


def test_stats(client):
    s = client.get("/api/faqs/stats").json()
    assert s["total"] == s["documents"] == s["indexed"] == 50
    assert s["learned"] == 0 and s["embedder"] == "hash-v1" and s["vector_store"] == "chromadb"


def test_learn_new_answer_then_find_it(client):
    body = {"question": "Can I pick up my order from a store?", "category": "Orders",
            "answer": "NovaShop is online only, so orders are delivered rather than picked up."}
    r = client.post("/api/faqs", json=body)
    assert r.status_code == 201 and r.json()["created"] is True
    faq = r.json()["faq"]
    assert faq["origin"] == "learned" and faq["id"].startswith("learned-") and faq["learned_at"]

    # in the document (source of truth), in the vector index, and in the help center list
    assert faq["question"] in get_settings().learned_faqs_path.read_text(encoding="utf-8")
    assert client.get("/api/faqs/stats").json()["learned"] == 1
    hits = client.get("/api/faqs", params={"q": "pick up order from store"}).json()
    assert hits[0]["id"] == faq["id"]

    # the same question again is recognised as a duplicate
    again = client.post("/api/faqs", json=body).json()
    assert again["created"] is False and again["faq"]["id"] == faq["id"]
    assert client.get("/api/faqs/stats").json()["learned"] == 1


def test_delete_learned_only(client):
    faq = client.post("/api/faqs", json={"question": "Do you sell refurbished items?", "category": "Products",
                                         "answer": "Not at the moment; every item we sell is new."}).json()["faq"]
    assert client.delete(f"/api/faqs/{faq['id']}").status_code == 200
    assert client.get("/api/faqs/stats").json() == {**client.get("/api/faqs/stats").json(), "learned": 0, "indexed": 50}
    assert client.delete("/api/faqs/shipping_faq-1").status_code == 409
    assert client.delete("/api/faqs/nope").status_code == 404


def test_index_follows_document_edits(client):
    path = get_settings().faqs_dir / "cart_faq.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Is there a minimum order value?",
                                                             "Is there a minimum basket amount?"), encoding="utf-8")
    hits = client.get("/api/faqs", params={"q": "minimum basket amount"}).json()
    assert hits[0]["question"] == "Is there a minimum basket amount?"


def test_agent_answers_new_question_and_saves_it(client):
    from tests.test_agents import call, run, text

    question = "Do you offer student discounts?"
    first = run(question, [
        call("transfer_to_support_agent"),
        call("search_faqs", query=question),
        call("record_answer", question=question, category="Payments", based_on="general_knowledge",
             answer="We don't have a student discount right now, but NovaPoints and sale alerts help you save."),
        text("We don't have a student discount right now, but NovaPoints and sale alerts help you save."),
    ], conversation_id="learn")
    saved = [a for a in first.attachments if a.type == "knowledge_saved"]
    assert saved and saved[0].created and saved[0].faq.origin == "learned"
    assert saved[0].faq.status == "pending"  # waits for review
    assert first.tool == "faq_docs" and first.intent == "record_answer"

    from app.agents.tools import search_faqs
    # not used before someone approves it
    result = json.loads(search_faqs("student discount offer"))
    assert all(m["id"] != saved[0].faq.id for m in result.get("matches", []))
    assert client.post(f"/api/faqs/{saved[0].faq.id}/approve").status_code == 200
    # asked again (in other words): now a strong vector match from the learned entry
    result = json.loads(search_faqs("student discount offer"))
    assert result["match"] == "strong" and result["matches"][0]["id"] == saved[0].faq.id


def test_faq_card_marked_related_when_answer_is_new(client):
    from tests.test_agents import call, run, text

    question = "How do I clean white leather sneakers?"
    res = run(question, [
        call("transfer_to_support_agent"),
        call("search_faqs", query=question),
        call("record_answer", question=question, category="Products", based_on="general_knowledge",
             answer="Wipe them with a soft cloth, mild soap and water, then let them air dry."),
        text("Wipe them with a soft cloth, mild soap and water, then let them air dry."),
    ], conversation_id="related")
    kinds = {a.type: a for a in res.attachments}
    assert kinds["knowledge_saved"].created
    assert "faq" not in kinds or kinds["faq"].used is False


def test_faq_card_used_when_answered_from_faq(client):
    from tests.test_agents import call, run, text

    question = "When will I receive my refund?"
    res = run(question, [
        call("transfer_to_support_agent"),
        call("search_faqs", query=question),
        call("record_answer", question=question, category="Returns", based_on="faq",
             answer="Within 5-7 business days after we receive the return."),
        text("Within 5-7 business days after we receive the return."),
    ], conversation_id="used")
    faq = next(a for a in res.attachments if a.type == "faq")
    assert faq.used and not any(a.type == "knowledge_saved" for a in res.attachments)


def test_off_topic_answer_is_not_saved(client):
    from tests.test_agents import call, run, text

    question = "What's the capital of France?"
    res = run(question, [
        call("transfer_to_support_agent"),
        call("search_faqs", query=question),
        call("record_answer", question=question, category="Account", based_on="off_topic", answer="Paris."),
        text("I can help with NovaShop orders, the cart, returns, shipping, payments and products."),
    ], conversation_id="offtopic")
    assert not any(a.type == "knowledge_saved" for a in res.attachments)
    assert client.get("/api/faqs/stats").json()["learned"] == 0
