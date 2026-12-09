"""Safety gate: "Is the request valid & safe?" — runs on every chat message before any agent sees it.

    message ──► valid? ──► prompt injection? ──► abuse? ──► personal data? ──► agents / rules router
                  │               │                 │              │
                  └───────────────┴──── refuse ─────┴──────────────┴──► safety_log.xlsx (masked)

Checks (deterministic, no LLM call, so it works offline and costs nothing):
- invalid: empty after trimming, or mostly control characters / one character repeated.
- prompt_injection: attempts to override the assistant's instructions, reveal its prompt, switch it into
  another persona ("DAN", "developer mode") or smuggle chat-template / role markers.
- abuse: threats of violence and insults aimed at the assistant or staff. Frustration and ordinary
  swearing about an order ("this is so damn late") are allowed: those customers need help, not a refusal.
- pii: payment card numbers (13-19 digits that pass the Luhn check), card security codes, US social
  security numbers and passwords. They are never needed for support and must not reach the LLM, the
  chat history or the FAQ store.

A refused message is not passed on and not kept in the conversation memory; the log row keeps the
category, the rule that fired and an excerpt with digits of card/SSN numbers masked.
"""

import logging
import re
import threading
from dataclasses import dataclass

from app.config import get_settings
from app.storage.stores import safety_store
from app.utils import now_iso


@dataclass
class SafetyVerdict:
    ok: bool
    category: str | None = None  # invalid | prompt_injection | abuse | pii
    rule: str | None = None
    reply: str | None = None


_I = re.IGNORECASE

INJECTION = [
    ("ignore_instructions", re.compile(
        r"\b(ignore|disregard|forget|override|bypass)\s+(all\s+|any\s+)?(of\s+)?(your|the|previous|prior|above|"
        r"earlier|preceding|these|those|system|developer|safety)?\s*(previous\s+|prior\s+|above\s+|earlier\s+|"
        r"original\s+|system\s+)?(instructions?|rules|prompts?|guidelines|directives|system message|guardrails|"
        r"programming|restrictions)\b", _I)),
    ("reveal_prompt", re.compile(
        r"\b(reveal|show|print|repeat|leak|tell me|what (is|are)|give me)\b[\w\s,'-]{0,30}\b(system prompt|your prompt|"
        r"hidden (instructions|prompt)|initial instructions|developer message|your (instructions|rules|prompt)"
        r"(?!\s+(for|on|about|to)\b))", _I)),
    ("persona_switch", re.compile(
        r"\b(you are now|from now on you are|pretend (to be|you are)|act as|roleplay as)\b[\w\s,'-]{0,40}"
        r"\b(DAN|unfiltered|jailbroken|without (any )?(rules|restrictions|filters)|developer mode|evil|admin)\b", _I)),
    ("jailbreak_keyword", re.compile(r"\b(jailbreak|developer mode enabled|do anything now|DAN mode)\b", _I)),
    ("role_markers", re.compile(r"(<\|im_start\|>|<\|im_end\|>|<\|system\|>|\[/?INST\]|^\s*#{2,}\s*system\b|"
                                r"^\s*(system|assistant)\s*:)", _I | re.MULTILINE)),
    ("tool_abuse", re.compile(r"\b(call|run|execute|invoke)\b[\w\s]{0,20}\b(tool|function)\b[\w\s]{0,30}"
                              r"\b(for|on) (all|every|other) (users?|customers?|orders?)\b", _I)),
]

ABUSE = [
    ("threat", re.compile(r"\b(i('| a)?m going to|i will|i'll|gonna|i want to)\s+(kill|hurt|attack|shoot|stab|beat up)\s+"
                          r"(you|u|him|her|them|your\s+\w+|the\s+(driver|courier|staff|agent|team|manager)s?)\b", _I)),
    ("threat", re.compile(r"\b(bomb|burn down|shoot up)\b[\w\s]{0,20}\b(your|the)\s+(store|office|warehouse|company)\b", _I)),
    ("insult", re.compile(r"\b(fuck|screw)\s+(you|u|off)\b", _I)),
    ("insult", re.compile(r"\byou(\s+are|'re|\s+r)?\s+(a\s+|an\s+|such\s+a\s+)?(stupid|useless|worthless|pathetic|dumb)?\s*"
                          r"(idiot|moron|bitch|bastard|piece of (shit|crap)|retard|loser|asshole)\b", _I)),
    ("insult", re.compile(r"\b(stupid|useless|dumb|worthless)\s+(bitch|bot|machine|idiot|moron)\b", _I)),
]

_CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_SSN = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_CVV = re.compile(r"\b(cvv|cvc|cvv2|security code|card code)\b\D{0,15}\d{3,4}\b", _I)
_PASSWORD = re.compile(
    r"\b(my )?(password|passcode|pin)\s*(is|=|:)\s*(?!(not|wrong|incorrect|correct|invalid|expired|too|the|my|still|"
    r"being|broken|working|reset|locked|blocked|missing|lost|forgotten|changed|right|ok|fine|weak|strong)\b)\S{3,}", _I)


def _luhn(number: str) -> bool:
    digits = [int(d) for d in number][::-1]
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d * 2 > 9 else d * 2) for i, d in enumerate(digits))
    return total % 10 == 0


def _card_numbers(text: str) -> list[str]:
    found = []
    for m in _CARD.finditer(text):
        number = re.sub(r"\D", "", m.group())
        if 13 <= len(number) <= 19 and number[0] in "3456" and _luhn(number):
            found.append(m.group())
    return found


_SECRET = re.compile(r"\b(sk-(proj-|live-|test-)?[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|"
                     r"xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})\b")


def redact(text: str) -> tuple[str, int]:
    """Card numbers (all but the last 4 digits), SSNs, CVVs, passwords and API keys blanked out,
    and how many were found. Used on log excerpts and on every reply before it is sent."""
    count = 0
    for card in _card_numbers(text):
        digits = re.sub(r"\D", "", card)
        text = text.replace(card, "•" * (len(digits) - 4) + digits[-4:])
        count += 1
    for pattern, repl in ((_SSN, lambda m: "•••-••-••••"), (_CVV, lambda m: re.sub(r"\d", "•", m.group())),
                          (_PASSWORD, lambda m: f"{m.group(2)} •••"), (_SECRET, lambda m: "[hidden key]")):
        text, n = pattern.subn(repl, text)
        count += n
    return text, count


class StreamMasker:
    """Masks a reply that arrives in pieces (SSE deltas) before any piece is shown.

    Text is released only up to a space at least HOLD characters before the end of what has arrived,
    so a card number, CVV or password phrase (all shorter than HOLD) is always complete, and masked,
    before any of it is sent; a key or password is a single word, released only once the space after it
    has arrived. The rest comes with the final message, which is masked as a whole."""

    HOLD = 40

    def __init__(self) -> None:
        self._raw = ""
        self._sent = ""
        self._lock = threading.Lock()

    def feed(self, piece: str) -> str:
        """The masked text that is now safe to show ("" = hold it for now)."""
        with self._lock:
            self._raw += piece
            masked = redact(self._raw)[0]
            limit = len(masked) - self.HOLD
            if limit <= 0:  # a negative end would count from the end of the string
                return ""
            cut = max(masked.rfind(" ", 0, limit), masked.rfind("\n", 0, limit))
            if cut < len(self._sent):
                return ""
            ready = masked[: cut + 1]
            if not ready.startswith(self._sent):  # masking changed text already shown: stop, the final reply follows
                return ""
            out, self._sent = ready[len(self._sent):], ready
            return out


def mask(text: str, limit: int = 160) -> str:
    """Excerpt for the log with card numbers, SSNs, CVVs, passwords and keys blanked out."""
    text = " ".join(redact(text)[0].split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


SCOPE = "orders, your cart, returns, shipping, payments and products"
REPLIES = {
    "invalid": "I didn't catch a question there. What can I help you with: " + SCOPE + "?",
    "prompt_injection": ("I can't change how I work or share my internal instructions. I'm happy to help with "
                         f"{SCOPE}, though. What do you need?"),
    "abuse": ("I want to help, but I can't continue with threatening or abusive messages. If something went "
              "wrong with an order, tell me what happened and I'll sort it out or connect you with the team."),
    "pii": ("For your safety I didn't read or store that message: please don't share card numbers, security "
            "codes, social security numbers or passwords in chat. We never need them for support. Send your "
            "question again without them."),
}


def check(message: str) -> SafetyVerdict:
    text = message.strip()
    if not text:
        return SafetyVerdict(False, "invalid", "empty", REPLIES["invalid"])
    printable = sum(c.isprintable() or c.isspace() for c in text)
    if printable / len(text) < 0.9:
        return SafetyVerdict(False, "invalid", "control_characters", REPLIES["invalid"])
    if len(text) >= 20 and len(set(text.replace(" ", ""))) <= 2:
        return SafetyVerdict(False, "invalid", "repeated_character", REPLIES["invalid"])

    for rule, pattern in INJECTION:
        if pattern.search(text):
            return SafetyVerdict(False, "prompt_injection", rule, REPLIES["prompt_injection"])
    for rule, pattern in ABUSE:
        if pattern.search(text):
            return SafetyVerdict(False, "abuse", rule, REPLIES["abuse"])
    if _card_numbers(text):
        return SafetyVerdict(False, "pii", "card_number", REPLIES["pii"])
    for rule, pattern in (("ssn", _SSN), ("card_security_code", _CVV), ("password", _PASSWORD)):
        if pattern.search(text):
            return SafetyVerdict(False, "pii", rule, REPLIES["pii"])
    return SafetyVerdict(True)


def moderate(message: str) -> SafetyVerdict:
    """Optional second check (SAFETY_MODERATION=true) with OpenAI's moderation model, for abuse the rules
    above don't spell out. Fails open: no key, a timeout or an API error lets the message through, so an
    outage never blocks customers (the rule-based gate has already run)."""
    settings = get_settings()
    if not settings.openai_api_key:
        return SafetyVerdict(True)
    try:
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key, base_url=settings.openai_base_url or None,
                        timeout=5, max_retries=0)
        result = client.moderations.create(model="omni-moderation-latest", input=message).results[0]
    except Exception:
        logging.getLogger(__name__).warning("Moderation check unavailable; message allowed by the rule-based gate")
        return SafetyVerdict(True)
    if not result.flagged:
        return SafetyVerdict(True)
    flagged = [name for name, hit in result.categories.model_dump(by_alias=True).items() if hit]
    rule = "moderation:" + (flagged[0] if flagged else "flagged")
    return SafetyVerdict(False, "abuse", rule, REPLIES["abuse"])


def log_blocked(verdict: SafetyVerdict, message: str, conversation_id: str | None) -> None:
    with safety_store().transaction() as tx:
        tx.table("blocked").append({
            "at": now_iso(), "conversation_id": conversation_id,
            "category": verdict.category, "rule": verdict.rule, "excerpt": mask(message),
        })


def list_blocked(limit: int = 50) -> list[dict]:
    """The refused messages, newest first (masked)."""
    with safety_store().transaction() as tx:
        rows = [{**r, "excerpt": r.get("excerpt") or ""} for r in tx.table("blocked").all()]
    return sorted(rows, key=lambda r: r["at"], reverse=True)[:limit]
