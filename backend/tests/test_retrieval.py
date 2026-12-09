"""Hybrid retrieval (dense + BM25), the shared vector store, settings from env, and the eval metrics.
Offline: hash embedder (conftest), no API key."""

import os

import pytest

from app.config import get_settings


def _ids(faqs):
    return [f.id for f in faqs]


# ---- BM25 and fusion --------------------------------------------------------------------------

def test_bm25_ranks_exact_terms_first(client):
    from app.rag.vector_store import Bm25Index
    from app.services.faq_service import load_faqs

    index = Bm25Index(load_faqs())
    assert index.rank("EMI")[0] == "payments_faq-3"
    assert index.rank("PO box")[0] == "shipping_faq-8"
    assert index.rank("the and of") == []  # stop words only: no keyword signal
    assert all(f.startswith("payments") for f in index.rank("EMI", category="Payments"))
    assert index.rank("EMI", category="Shipping") == []


def test_rrf_rewards_agreement_between_rankings():
    from app.rag.vector_store import rrf

    assert rrf([(["a", "b", "c"], 1.0), (["b", "c"], 1.0)], k=60)[0] == "b"
    assert rrf([(["a", "b"], 1.0), (["b"], 0.0)], k=60) == ["a", "b"]  # weight 0 = ranking ignored


def test_hybrid_keeps_cosine_scores_and_thresholds(client):
    from app.services import faq_service

    dense, _ = faq_service.semantic_search("no-cost EMI", k=50, mode="dense")
    hybrid, _ = faq_service.semantic_search("no-cost EMI", k=3, mode="hybrid")
    cosine = {f.id: f.score for f in dense}
    assert hybrid[0].id == "payments_faq-3"
    assert all(f.score == cosine[f.id] for f in hybrid)  # Faq.score is still the similarity


def test_bm25_weight_zero_is_dense_ranking(client, monkeypatch):
    from app.services import faq_service

    monkeypatch.setattr(get_settings(), "rag_bm25_weight", 0.0)
    for q in ("how do I get my money back", "PO box", "is my card safe"):
        dense, _ = faq_service.semantic_search(q, k=5, mode="dense")
        hybrid, _ = faq_service.semantic_search(q, k=5, mode="hybrid")
        assert _ids(hybrid)[:3] == _ids(dense)[:3]


def _fused_order(monkeypatch, cosine: dict[str, float], bm25: dict[str, float], mode: str) -> list[str]:
    """Run FaqVectorStore.search with controlled dense and BM25 scores (the hash embedder used in tests
    is itself word-overlap, so it can't show what BM25 adds)."""
    from app.services import faq_service

    store = faq_service._store()
    faqs = {f.id: f for f in faq_service.load_faqs()}
    pool = {fid: s for fid, s in cosine.items() if fid != "returns_policy-2"}  # this one: BM25-only candidate
    fetched = []

    def fake_dense(vec, k, category, kind, ids=None):
        if ids:
            fetched.extend(ids)
        chosen = {fid: cosine[fid] for fid in ids} if ids else pool
        return {fid: faqs[fid].model_copy(update={"score": s}) for fid, s in chosen.items()}

    monkeypatch.setattr(store, "_dense", fake_dense)
    monkeypatch.setattr(store._bm25, "scores", lambda q, category=None, limit=10: bm25)
    order = _ids(store.search("anything", k=4, mode=mode))
    assert fetched == ["returns_policy-2"]  # the BM25-only hit got its real similarity fetched
    return order


def test_score_fusion_breaks_near_ties_but_keeps_clear_semantic_wins(client, monkeypatch):
    bm25 = {"payments_faq-2": 8.0, "returns_policy-2": 2.0}
    # near tie (0.62 vs 0.60): the exact keyword match wins
    near = {"shipping_faq-2": 0.62, "payments_faq-2": 0.60, "cart_faq-6": 0.40, "returns_policy-2": 0.30}
    assert _fused_order(monkeypatch, near, bm25, "hybrid")[0] == "payments_faq-2"
    # clear semantic winner (0.75 vs 0.60): BM25 doesn't override it
    clear = {**near, "shipping_faq-2": 0.75}
    assert _fused_order(monkeypatch, clear, bm25, "hybrid")[:2] == ["shipping_faq-2", "payments_faq-2"]


def test_rrf_overrides_a_clear_semantic_win(client, monkeypatch):
    """Why hybrid_rrf isn't the default: ranks only, so a keyword hit beats a much better semantic match."""
    bm25 = {"payments_faq-2": 8.0, "returns_policy-2": 2.0}
    clear = {"shipping_faq-2": 0.75, "payments_faq-2": 0.60, "cart_faq-6": 0.40, "returns_policy-2": 0.30}
    assert _fused_order(monkeypatch, clear, bm25, "hybrid_rrf")[0] == "payments_faq-2"


def test_duplicate_check_stays_dense(client):
    from app.services import faq_service

    a, _ = faq_service.semantic_search("Do you ship internationally?", k=3, kind="q", mode="hybrid")
    b, _ = faq_service.semantic_search("Do you ship internationally?", k=3, kind="q", mode="dense")
    assert _ids(a) == _ids(b) and a[0].score == pytest.approx(1.0, abs=1e-3)


# ---- one shared store, re-synced only when the documents change ------------------------------------

def test_store_is_shared_and_resyncs_only_when_documents_change(client, monkeypatch):
    from app.rag.vector_store import FaqVectorStore
    from app.services import faq_service

    syncs = []
    real_sync = FaqVectorStore.sync
    monkeypatch.setattr(FaqVectorStore, "sync", lambda self, faqs: syncs.append(len(faqs)) or real_sync(self, faqs))

    first = faq_service._store()
    client.get("/api/faqs", params={"q": "refund"})          # REST route
    faq_service.semantic_search("refund")                    # agent tool path
    assert faq_service._store() is first and syncs == []    # nothing changed: no re-sync

    body = {"question": "Do you sell e-gift vouchers by email?", "category": "Payments",
            "answer": "Yes, digital gift cards are delivered by email within minutes."}
    assert client.post("/api/faqs", json=body).json()["created"] is True
    assert syncs, "a new learned answer re-syncs the shared index"
    hits = client.get("/api/faqs", params={"q": "e-gift vouchers by email"}).json()
    assert hits[0]["question"] == body["question"]           # every caller sees it at once


def test_store_follows_a_hand_edited_document(client):
    from app.services import faq_service

    faq_service._store()
    path = get_settings().faqs_dir / "shipping_faq.md"
    path.write_text(path.read_text(encoding="utf-8") +
                    "\n## Do you deliver on Sundays?\nYes, in major cities, with Express shipping.\n", encoding="utf-8")
    hits, _ = faq_service.semantic_search("deliver on Sundays", k=1)
    assert hits[0].question == "Do you deliver on Sundays?"


# ---- settings come from the environment / .env -----------------------------------------------------

def test_settings_read_agent_and_rag_options_from_env(monkeypatch):
    for name, value in {"AGENT_MAX_TURNS": "3", "AGENT_MAX_ITER": "4", "RAG_RETRIEVAL": "dense",
                        "RAG_TOP_K": "5", "RAG_BM25_WEIGHT": "0.2", "OPENAI_MODEL": "gpt-test",
                        "OPENAI_EMBEDDING_MODEL": "emb-test", "OPENAI_TEMPERATURE": "0.1"}.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        s = get_settings()
        assert (s.agent_max_turns, s.agent_max_iter, s.rag_retrieval, s.rag_top_k) == (3, 4, "dense", 5)
        assert (s.rag_bm25_weight, s.openai_model, s.openai_embedding_model, s.openai_temperature) == \
            (0.2, "gpt-test", "emb-test", 0.1)
    finally:
        get_settings.cache_clear()


def test_dotenv_reaches_os_environ_without_overriding(tmp_path, monkeypatch):
    from dotenv import load_dotenv

    env = tmp_path / ".env"
    env.write_text("NOVA_TEST_FROM_FILE=file\nNOVA_TEST_ALREADY_SET=file\n", encoding="utf-8")
    monkeypatch.setenv("NOVA_TEST_ALREADY_SET", "shell")
    monkeypatch.delenv("NOVA_TEST_FROM_FILE", raising=False)
    load_dotenv(env, override=False)  # what app/config.py does with backend/.env
    try:
        assert os.environ["NOVA_TEST_FROM_FILE"] == "file"   # libraries like CrewAI see .env values
        assert os.environ["NOVA_TEST_ALREADY_SET"] == "shell"  # the real environment wins
    finally:
        os.environ.pop("NOVA_TEST_FROM_FILE", None)


def test_agent_max_turns_stops_a_handoff_loop(client, monkeypatch):
    import asyncio

    from app.agents.runner import run_chat
    from app.schemas.chat import ChatRequest
    from tests.test_agents import ScriptedLLM, call

    monkeypatch.setenv("AGENT_MAX_TURNS", "3")
    get_settings.cache_clear()
    loop = [call("transfer_to_order_agent"), call("transfer_to_support_agent"), call("transfer_to_order_agent"),
            call("transfer_to_support_agent")]
    llm = ScriptedLLM(loop)
    res = asyncio.run(run_chat(ChatRequest(conversation_id="loop", message="ping-pong"), llm=llm))
    assert res.route == ["managing_agent", "order_agent", "support_agent"]  # 3 turns, then stopped
    assert "couldn't finish" in res.reply


# ---- eval metrics ------------------------------------------------------------------------------------

def test_eval_metrics():
    from eval.run_eval import rank_of, summarize

    assert rank_of("b", ["a", "b"]) == 2 and rank_of("x", ["a"]) is None
    rows = [
        {"expected": "a", "type": "paraphrase", "dense": {"rank": 1, "verdict": "strong"}},
        {"expected": "b", "type": "keyword", "dense": {"rank": 2, "verdict": "strong"}},
        {"expected": "c", "type": "keyword", "dense": {"rank": None, "verdict": "none"}},
        {"expected": None, "type": "no_answer", "dense": {"rank": None, "verdict": "weak"}},
    ]
    m = summarize(rows, "dense")
    assert (m["hit@1"], m["hit@3"], m["mrr@10"]) == (0.333, 0.667, 0.5)
    assert m["strong_and_correct"] == 0.333 and m["no_answer_rejected"] == 1.0


# ---- verdict: exact keyword matches are kept even below the similarity threshold --------------------

def test_verdict_keeps_exact_keyword_matches_in_hybrid_mode(client):
    from types import SimpleNamespace

    from app.services import faq_service

    faqs = {f.id: f for f in faq_service.load_faqs()}
    emb = SimpleNamespace(strong_match=0.60, weak_match=0.40)
    amex = faqs["payments_faq-2"].model_copy(update={"score": 0.32})   # lists American Express, low cosine
    other = faqs["shipping_faq-2"].model_copy(update={"score": 0.30})
    assert faq_service.keyword_match("American Express", amex)
    assert not faq_service.keyword_match("American Express bitcoin", amex)  # every keyword must be there

    assert faq_service.verdict("American Express", [amex, other], emb, hybrid=True) == ("weak", [amex])
    assert faq_service.verdict("American Express", [amex, other], emb, hybrid=False) == ("none", [])
    assert faq_service.verdict("pay with bitcoin", [amex, other], emb, hybrid=True) == ("none", [])
    strong = amex.model_copy(update={"score": 0.7})
    assert faq_service.verdict("anything", [strong], emb, hybrid=True)[0] == "strong"
    assert faq_service.verdict("anything", [], emb) == ("none", [])
