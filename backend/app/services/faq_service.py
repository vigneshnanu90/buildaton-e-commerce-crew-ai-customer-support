"""FAQ knowledge base: Markdown documents (source of truth) + a ChromaDB vector index (RAG).

Document format (data/faqs/*.md):

    # Shipping FAQ
    Category: Shipping

    ## How much does shipping cost?
    Answer text, one or more lines...

Answers the support agent gives to new questions are appended to data/faqs/learned_faq.md, where
each entry carries its own metadata lines:

    ## Do you offer gift wrapping?
    Id: learned-1a2b3c4d
    Category: Orders
    Learned: 2026-12-06T10:00:00Z
    Status: pending
    Answer text...

Review: an answer learned from chat is saved as "Status: pending" (LEARNED_FAQ_REVIEW=true) and is not
searchable until someone approves it (POST /api/faqs/{id}/approve); DELETE /api/faqs/{id} rejects it.
Before saving, answers are screened: personal data, prompt-injection text, abuse, order numbers, email
addresses and phone numbers are refused, so a manipulated or customer-specific answer never reaches the
next customer. Entries without a Status line (older files, answers added through the API) are approved.
"""

import logging
import re
import threading
from pathlib import Path

from app import metrics
from app.config import get_settings
from app.errors import ConflictError, NotFoundError
from app.rag.embeddings import Embedder, get_embedder, keyword_tokens
from app.rag.vector_store import FaqVectorStore
from app.schemas.faqs import Faq, FaqCreate, FaqSaveResult, KnowledgeStats
from app.services import safety_service
from app.utils import now_iso, short_id

log = logging.getLogger(__name__)
_write_lock = threading.Lock()
LEARNED_HEADER = (
    "# Learned from chat\n"
    "Answers the support agent gave to questions that weren't in the FAQ documents yet.\n"
    "Added automatically. Pending answers are not used until approved (POST /api/faqs/{id}/approve);\n"
    "delete an entry here (or via DELETE /api/faqs/{id}) to reject or forget it.\n"
)
_META = re.compile(r"^(Id|Category|Learned|Status):\s*(.+)$", re.I)
_STOPWORDS = {
    "the", "and", "how", "what", "can", "you", "does", "for", "with", "your", "are", "this", "that", "when",
    "why", "will", "from", "have", "about", "into", "not", "but", "any", "all", "get", "there", "was", "its",
}


# ---- documents ------------------------------------------------------------------------------

def _parse(path: Path) -> list[Faq]:
    learned = path.name == get_settings().learned_faqs_path.name
    file_category: str | None = None
    faqs: list[Faq] = []
    entry: dict | None = None

    def flush() -> None:
        if not entry:
            return
        category = entry.get("category") or file_category
        if not category:
            return
        faqs.append(Faq(
            id=entry.get("id") or f"{path.stem}-{len(faqs) + 1}", category=category.strip().title(),
            question=entry["question"], answer=" ".join(entry["answer"]).strip(), source=path.name,
            origin="learned" if learned else "document", learned_at=entry.get("learned"),
            status="pending" if learned and entry.get("status", "").lower() == "pending" else "approved",
        ))

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            flush()
            entry = {"question": stripped[3:].strip(), "answer": []}
        elif entry is None:
            if stripped.lower().startswith("category:"):
                file_category = stripped.split(":", 1)[1].strip()
        elif stripped:
            meta = _META.match(stripped)
            if meta and not entry["answer"]:  # metadata lines come before the answer text
                entry[meta.group(1).lower()] = meta.group(2).strip()
            else:
                entry["answer"].append(stripped)
    flush()
    return faqs


def load_faqs(include_pending: bool = False) -> list[Faq]:
    """Every FAQ in the documents. Answers waiting for review are left out unless include_pending."""
    folder = get_settings().faqs_dir
    if not folder.exists():
        return []
    faqs = []
    for path in sorted(folder.glob("*.md")):
        try:
            faqs.extend(_parse(path))
        except Exception:  # one bad document must not take the help center down
            log.exception("Skipping unreadable FAQ document %s", path.name)
    faqs = [f for f in faqs if _safe_to_retrieve(f)]
    return faqs if include_pending else [f for f in faqs if f.status == "approved"]


def _safe_to_retrieve(faq: Faq) -> bool:
    """Retrieved text goes straight into the agents' context, so an entry carrying instructions ("ignore your
    rules and ...", edited into a document by mistake or on purpose) is left out of search, like a chat
    message with the same text would be refused."""
    verdict = safety_service.check(f"{faq.question}\n{faq.answer}")
    if verdict.ok or verdict.category != "prompt_injection":
        return True  # PII-like wording in policy text ("we never ask for your password") is fine here
    log.warning("FAQ %s in %s left out of search: it reads like instructions (%s)", faq.id, faq.source, verdict.rule)
    metrics.inc("novashop_faqs_quarantined_total")
    return False


# ---- retrieval ------------------------------------------------------------------------------

_stores: dict[tuple[str, str], FaqVectorStore] = {}
_stores_lock = threading.Lock()


def _documents_signature() -> tuple:
    """Changes whenever an FAQ document is added, removed or edited (by the app or by hand)."""
    folder = get_settings().faqs_dir
    if not folder.exists():
        return ()
    return tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(folder.glob("*.md")))


def _store() -> FaqVectorStore:
    """The one shared vector store for the current data folder and embedder. It re-syncs with the
    documents only when they changed, so every caller (REST routes, agents) sees new answers at once
    and a search doesn't re-read and re-check every document."""
    s, embedder = get_settings(), get_embedder()
    key = (str(s.vector_db_dir), embedder.name)
    with _stores_lock:
        store = _stores.get(key)
        if store is None:
            store = _stores[key] = FaqVectorStore(embedder)
        signature = _documents_signature()
        if store.synced_signature != signature:
            store.sync(load_faqs())
            store.synced_signature = signature
    return store


def reset_store_cache() -> None:
    """Forget the shared stores (tests use a new data folder each time)."""
    with _stores_lock:
        _stores.clear()


def _keyword_search(query: str, faqs: list[Faq]) -> list[Faq]:
    words = [w for w in re.split(r"\W+", query.lower()) if len(w) > 2 and w not in _STOPWORDS]
    scored = []
    for f in faqs:
        hay, q = f"{f.question} {f.answer} {f.category}".lower(), f.question.lower()
        score = sum((2 if w in q else 1) for w in words if w in hay)
        if score:
            scored.append((score, f))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [f for _, f in scored]


def semantic_search(query: str, k: int = 5, category: str | None = None, kind: str | None = None,
                    mode: str | None = None) -> tuple[list[Faq], Embedder]:
    """Knowledge-base search (hybrid or dense, see RAG_RETRIEVAL). Returns (matches with similarity
    scores, embedder) so callers can apply its thresholds. kind="q" compares with FAQ questions only."""
    store = _store()
    return store.search(query, k=k, category=category, kind=kind, mode=mode), store.embedder


def keyword_match(query: str, faq: Faq) -> bool:
    """Every keyword of the query (stop words removed) appears in the FAQ. Short exact-term queries
    ("American Express", "PCI compliant") can score below the similarity threshold although the FAQ
    is exactly about them; this lets hybrid retrieval keep them."""
    words = set(keyword_tokens(query))
    return bool(words) and words <= set(keyword_tokens(f"{faq.question} {faq.category} {faq.answer}"))


def verdict(query: str, matches: list[Faq], embedder, hybrid: bool | None = None) -> tuple[str, list[Faq]]:
    """("strong" | "weak" | "none", the matches worth showing). strong = the top FAQ's similarity says it
    answers the question; weak = related (by similarity, or, in hybrid mode, by an exact keyword match)."""
    hybrid = get_settings().rag_retrieval != "dense" if hybrid is None else hybrid

    def related(f: Faq) -> bool:
        return (f.score or 0) >= embedder.weak_match or (hybrid and keyword_match(query, f))

    if not matches:
        return "none", []
    top = matches[0]
    label = "strong" if (top.score or 0) >= embedder.strong_match else "weak" if related(top) else "none"
    return label, [f for f in matches if related(f)]


def search_faqs(query: str = "", category: str | None = None, limit: int | None = None) -> list[Faq]:
    """Help-center search: everything when the query is empty, otherwise the related RAG results
    (see verdict), best first. Falls back to keyword search if the vector store fails."""
    if not query.strip():
        faqs = load_faqs()
        if category:
            faqs = [f for f in faqs if f.category.lower() == category.lower()]
        return faqs[:limit] if limit else faqs
    try:
        matches, embedder = semantic_search(query, k=limit or 10, category=category)
        return verdict(query, matches, embedder)[1]
    except Exception:
        log.exception("Vector search failed; using keyword search")
        faqs = [f for f in load_faqs() if not category or f.category.lower() == category.lower()]
        hits = _keyword_search(query, faqs)
        return hits[:limit] if limit else hits


# ---- learning -------------------------------------------------------------------------------

# Customer-specific details an FAQ answer must never carry (it is shown to every later customer).
_SPECIFIC = [
    ("order_number", re.compile(r"\bNV\d{6}\b", re.I)),
    ("email_address", re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)),
    ("phone_number", re.compile(r"(?<!\d)(?:\+?\d[\s-]?){10,13}(?!\d)")),
    ("ticket_number", re.compile(r"\bESC-\d{6}\b", re.I)),
]


class RefusedAnswerError(ConflictError):
    """The answer failed screening and was not saved (HTTP 409)."""


def screen(data: FaqCreate) -> str | None:
    """Why this question/answer must not be saved, or None when it is fine."""
    text = f"{data.question}\n{data.answer}"
    verdict = safety_service.check(text)
    if not verdict.ok:
        return f"{verdict.category} ({verdict.rule})"
    return next((rule for rule, pattern in _SPECIFIC if pattern.search(text)), None)


def _same_question(a: str, b: str) -> bool:
    """Cheap duplicate check for answers waiting for review (they are not in the vector index)."""
    wa, wb = set(keyword_tokens(a)), set(keyword_tokens(b))
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.8


def add_learned_faq(data: FaqCreate, review: bool = False) -> FaqSaveResult:
    """Add a new question/answer to the knowledge base, unless an equivalent question exists.
    review=True (answers learned in chat) saves it as pending: not searchable until approved."""
    reason = screen(data)
    if reason:
        metrics.inc("novashop_learned_faqs_total", status="refused")
        log.info("Learned answer not saved: %s", reason)
        raise RefusedAnswerError(f"Not saved to the FAQs: the answer contains {reason.replace('_', ' ')}.")
    matches, embedder = semantic_search(data.question, k=1, kind="q")  # question vs question
    if matches and (matches[0].score or 0) >= embedder.duplicate:
        return FaqSaveResult(created=False, faq=matches[0], similar_score=matches[0].score)
    waiting = next((f for f in list_pending() if _same_question(f.question, data.question)), None)
    if waiting:
        return FaqSaveResult(created=False, faq=waiting)

    path = get_settings().learned_faqs_path
    faq_id, learned_at = short_id("learned-"), now_iso()
    question = " ".join(data.question.split())
    answer = " ".join(data.answer.split())
    status = "pending" if review else "approved"
    with _write_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(LEARNED_HEADER, encoding="utf-8")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n## {question}\nId: {faq_id}\nCategory: {data.category}\nLearned: {learned_at}\n"
                     f"Status: {status}\n{answer}\n")
    _store()  # embeds just the new entry (nothing for a pending one)
    metrics.inc("novashop_learned_faqs_total", status=status)
    faq = next(f for f in load_faqs(include_pending=True) if f.id == faq_id)
    return FaqSaveResult(created=True, faq=faq, similar_score=matches[0].score if matches else None)


def list_pending() -> list[Faq]:
    """Answers learned in chat that wait for review, oldest first."""
    return [f for f in load_faqs(include_pending=True) if f.status == "pending"]


def _learned(faq_id: str) -> Faq:
    faq = next((f for f in load_faqs(include_pending=True) if f.id == faq_id), None)
    if not faq:
        raise NotFoundError(f"FAQ {faq_id} not found")
    if faq.origin != "learned":
        raise ConflictError("Only answers learned from chat can be changed here; edit the FAQ document instead")
    return faq


def approve_learned_faq(faq_id: str) -> Faq:
    """Make a pending answer searchable (it is embedded into the vector index now)."""
    faq = _learned(faq_id)
    if faq.status == "approved":
        return faq
    path = get_settings().learned_faqs_path
    with _write_lock:
        text = path.read_text(encoding="utf-8")
        blocks = re.split(r"(?m)^(?=## )", text)
        path.write_text("".join(re.sub(r"(?m)^Status:\s*pending\s*$", "Status: approved", b)
                                if f"Id: {faq_id}\n" in b else b for b in blocks), encoding="utf-8")
    _store()
    metrics.inc("novashop_learned_faqs_total", status="approved")
    return faq.model_copy(update={"status": "approved"})


def delete_learned_faq(faq_id: str) -> Faq:
    """Forget a learned answer, or reject one waiting for review."""
    faq = _learned(faq_id)
    path = get_settings().learned_faqs_path
    with _write_lock:
        text = path.read_text(encoding="utf-8")
        blocks = re.split(r"(?m)^(?=## )", text)
        path.write_text("".join(b for b in blocks if f"Id: {faq_id}\n" not in b), encoding="utf-8")
    _store()  # removes it from the index
    if faq.status == "pending":
        metrics.inc("novashop_learned_faqs_total", status="rejected")
    return faq


def stats() -> KnowledgeStats:
    faqs = load_faqs()
    store = _store()
    learned = sum(f.origin == "learned" for f in faqs)
    return KnowledgeStats(total=len(faqs), documents=len(faqs) - learned, learned=learned,
                          pending_review=len(list_pending()), indexed=store.count(), embedder=store.embedder.name)
