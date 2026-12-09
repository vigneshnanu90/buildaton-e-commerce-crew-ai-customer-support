"""Human escalation: save a ticket to escalations.xlsx and email the support inbox through Gmail.

- The email goes through a Gmail MCP server by default (GMAIL_TRANSPORT=mcp, app/services/gmail_mcp.py),
  or straight to smtp.gmail.com with an app password (GMAIL_TRANSPORT=smtp).
- Without an inbox (SUPPORT_INBOX / GMAIL_USER), or when sending fails, the ticket is saved as "queued".
- Queued tickets are retried in the background (retry_queued, started by main.py): after a failed try
  the next one waits ESCALATION_RETRY_BACKOFF_S, then 4x longer each time; after ESCALATION_MAX_ATTEMPTS
  tries the ticket is "failed" and logged as an error. Tickets queued while Gmail was off go out as
  soon as it is set up. The files go with the retry too.
- Files the customer attached in the conversation (upload_service) go with the email as attachments.
- Duplicates are refused: a second ticket for the same issue within
  ESCALATION_DEDUPE_HOURS (24 h) raises DuplicateEscalationError with the open ticket. The issue is the
  order ID when there is one, otherwise the subject (case, spaces and punctuation ignored).
"""

import logging
import re
import smtplib
import threading
from datetime import timedelta
from email.message import EmailMessage

from app import metrics
from app.config import Settings, get_settings
from app.errors import ConflictError, DuplicateEscalationError, NotFoundError
from app.schemas.escalations import EscalationRequest, EscalationTicket
from app.services import gmail_mcp, upload_service
from app.services.upload_service import StoredFile
from app.storage.stores import escalations_store
from app.utils import digits, now_iso, parse_iso

log = logging.getLogger(__name__)
EXPECTED_RESPONSE = "within 24 hours"
_retry_lock = threading.Lock()  # one retry run at a time (background loop and POST /api/escalations/retry)


def email_subject(ticket_id: str, req: EscalationRequest) -> str:
    return f"[{ticket_id}] {req.subject}"


def email_body(ticket_id: str, req: EscalationRequest, files: list[StoredFile]) -> str:
    listed = "".join(f"\n  - {f.filename} ({f.size / 1024:.0f} KB)" for f in files) or " none"
    return (
        f"New escalation {ticket_id}\n\n"
        f"Customer: {req.name} <{req.email}> (reply to this address)\n"
        f"Order: {req.order_id or '-'}\n"
        f"Conversation: {req.conversation_id or '-'}\n"
        f"Attachments:{listed}\n\n"
        f"{req.message}\n"
    )


def build_email(ticket_id: str, req: EscalationRequest, files: list[StoredFile]) -> EmailMessage:
    """The SMTP message (GMAIL_TRANSPORT=smtp)."""
    s = get_settings()
    msg = EmailMessage()
    msg["Subject"] = email_subject(ticket_id, req)
    msg["From"] = s.gmail_user
    msg["To"] = s.escalation_inbox
    msg["Reply-To"] = req.email
    msg["Message-ID"] = f"<{ticket_id.lower()}@novashop.support>"  # the same for every attempt of a ticket
    msg["X-NovaShop-Ticket"] = ticket_id
    msg.set_content(email_body(ticket_id, req, files))
    for f in files:
        maintype, subtype = f.content_type.split("/", 1)
        msg.add_attachment(f.path.read_bytes(), maintype=maintype, subtype=subtype, filename=f.filename)
    return msg


def _send_mcp(ticket_id: str, req: EscalationRequest, files: list[StoredFile]) -> None:
    reply = gmail_mcp.send_email(get_settings().escalation_inbox, email_subject(ticket_id, req),
                                 email_body(ticket_id, req, files), [f.path for f in files])
    log.info("Gmail MCP sent escalation %s: %s", ticket_id, reply[:200])


def _send(ticket_id: str, req: EscalationRequest, files: list[StoredFile]) -> None:
    if get_settings().gmail_transport == "mcp":
        _send_mcp(ticket_id, req, files)
    else:
        _send_gmail(build_email(ticket_id, req, files))


def _send_gmail(msg: EmailMessage) -> None:
    s = get_settings()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(s.gmail_user, s.gmail_app_password.replace(" ", ""))  # Google shows it as "abcd efgh ijkl mnop"
        smtp.send_message(msg)


# ---- duplicate check -----------------------------------------------------------------------------

def _issue(order_id: str | None, subject: str | None) -> tuple[str, str]:
    if order_id and str(order_id).strip():
        return "order", str(order_id).strip().upper()
    return "subject", " ".join(re.findall(r"[a-z0-9]+", (subject or "").lower()))


def find_duplicate(order_id: str | None, subject: str | None) -> EscalationTicket | None:
    """The newest ticket for the same issue opened by the customer
    within the dedupe window, if any."""
    hours = get_settings().escalation_dedupe_hours
    if hours <= 0:
        return None
    since = parse_iso(now_iso(-timedelta(hours=hours)))
    assert since is not None
    issue = _issue(order_id, subject)
    with escalations_store().transaction() as tx:
        rows = tx.table("tickets").all()
    same = [r for r in rows
            if (parse_iso(r.get("created_at")) or since) > since
            and _issue(r.get("order_id"), r.get("subject")) == issue]
    newest = max(same, key=lambda r: r["created_at"], default=None)
    return _to_ticket(newest) if newest else None


def create_escalation(req: EscalationRequest) -> EscalationTicket:
    settings = get_settings()
    existing = find_duplicate(req.order_id, req.subject)
    if existing:
        about = f"order {req.order_id.strip().upper()}" if req.order_id and req.order_id.strip() else "this issue"
        raise DuplicateEscalationError(
            f"Ticket {existing.ticket_id} for {about} was opened less than {settings.escalation_dedupe_hours} hours "
            f"ago and is still with the support team, who reply {existing.expected_response}. No second ticket "
            "was created.",
            {"ticket": existing.model_dump()},
        )

    files = upload_service.for_escalation(req.attachment_ids, req.conversation_id)
    ticket_id = "ESC-" + digits(6)
    sending = settings.gmail_enabled
    ticket = EscalationTicket(ticket_id=ticket_id, status="sending" if sending else "queued", created_at=now_iso(),
                              expected_response=EXPECTED_RESPONSE, attachments=[f.filename for f in files],
                              attempts=1 if sending else 0)
    # saved before the email goes out: a crash during the send leaves a "sending" ticket (checked by a
    # person later), never a sent email without a ticket or a ticket that is emailed twice
    row = {**req.model_dump(exclude={"attachment_ids"}), **ticket.model_dump(), "error": None,
           "attachments": ", ".join(ticket.attachments) or None,
           "last_attempt_at": ticket.created_at if sending else None, "next_attempt_at": None}
    with escalations_store().transaction() as tx:
        tx.table("tickets").append(row)
    upload_service.mark_sent(files, ticket_id)
    if not sending:
        return ticket
    error = _try_send(ticket_id, req, files)
    changes = {"status": "queued", "error": error, "next_attempt_at": _next_attempt(1)} if error else {"status": "sent"}
    with escalations_store().transaction() as tx:
        tx.table("tickets").update({"ticket_id": ticket_id}, changes)
    return ticket.model_copy(update={"status": changes["status"]})


def _try_send(ticket_id: str, req: EscalationRequest, files: list[StoredFile]) -> str | None:
    """Send the email; None when it went out, else the error (the ticket is kept either way)."""
    transport = get_settings().gmail_transport
    try:
        _send(ticket_id, req, files)
    except Exception as e:
        log.warning("Gmail escalation %s failed (%s): %s", ticket_id, transport, e)
        metrics.inc("novashop_escalation_emails_total", result="failed", transport=transport)
        return str(e)[:500]
    metrics.inc("novashop_escalation_emails_total", result="sent", transport=transport)
    return None


def _next_attempt(attempts: int) -> str:
    """When to try again after `attempts` failed tries: BACKOFF, 4x BACKOFF, 16x ..."""
    delay = get_settings().escalation_retry_backoff_s * 4 ** max(attempts - 1, 0)
    return now_iso(timedelta(seconds=delay))


def _due(row: dict, force: bool) -> bool:
    if row.get("status") != "queued":
        return False
    if force:
        return True
    due = parse_iso(row.get("next_attempt_at"))
    now = parse_iso(now_iso())
    return due is None or (now is not None and now >= due)


def retry_queued(force: bool = False) -> dict[str, int]:
    """Send the queued tickets that are due (force=True: all of them). Returns counts by outcome.
    Does nothing while Gmail is off: those tickets wait, without using up attempts."""
    settings = get_settings()
    counts = {"sent": 0, "retry_later": 0, "failed": 0, "needs_check": 0}
    if not settings.gmail_enabled or not escalations_store().exists():
        return counts
    if not _retry_lock.acquire(blocking=False):
        return counts  # another run is sending them right now
    try:
        _retry(force, counts)
    finally:
        _retry_lock.release()
    return counts


def _retry(force: bool, counts: dict[str, int]) -> None:
    settings = get_settings()
    counts["needs_check"] = _flag_interrupted(settings)
    with escalations_store().transaction() as tx:
        due = [r for r in tx.table("tickets").all() if _due(r, force)]
    for row in due:
        try:
            _retry_one(row, settings, counts)
        except Exception:  # one unreadable ticket must not stop the others
            log.exception("Retrying escalation %s failed", row.get("ticket_id"))


def _retry_one(row: dict, settings: Settings, counts: dict[str, int]) -> None:
    req = EscalationRequest(**{k: row.get(k) for k in ("name", "email", "subject", "message", "order_id",
                                                         "conversation_id")})
    files = upload_service.for_ticket(row["ticket_id"])
    attempts = int(row.get("attempts") or 0) + 1
    with escalations_store().transaction() as tx:  # claimed first: see create_escalation
        tx.table("tickets").update({"ticket_id": row["ticket_id"]},
                                   {"status": "sending", "attempts": attempts, "last_attempt_at": now_iso()})
    error = _try_send(row["ticket_id"], req, files)
    changes: dict = {"attempts": attempts, "last_attempt_at": now_iso(), "error": error}
    if not error:
        changes.update(status="sent", next_attempt_at=None)
        counts["sent"] += 1
        metrics.inc("novashop_escalation_emails_total", result="retry_sent", transport=settings.gmail_transport)
        log.info("Escalation %s sent on attempt %d", row["ticket_id"], attempts)
    elif attempts >= settings.escalation_max_attempts:
        changes.update(status="failed", next_attempt_at=None)
        counts["failed"] += 1
        metrics.inc("novashop_escalation_emails_total", result="gave_up", transport=settings.gmail_transport)
        log.error("Escalation %s could not be emailed after %d attempts; it needs manual follow-up: %s",
                  row["ticket_id"], attempts, error)
    else:
        changes.update(status="queued", next_attempt_at=_next_attempt(attempts))
        counts["retry_later"] += 1
    with escalations_store().transaction() as tx:
        tx.table("tickets").update({"ticket_id": row["ticket_id"]}, changes)


def _flag_interrupted(settings: Settings) -> int:
    """Tickets left "sending" by a stopped process: the email may or may not have gone out, so they are
    never sent again automatically; a person checks the support inbox (runbook: emails-unconfirmed)."""
    cutoff = parse_iso(now_iso(-timedelta(seconds=settings.escalation_sending_stale_s)))
    assert cutoff is not None
    with escalations_store().transaction() as tx:
        stale = [r for r in tx.table("tickets").all() if r.get("status") == "sending"
                 and (parse_iso(r.get("last_attempt_at")) or cutoff) <= cutoff]
        for r in stale:
            tx.table("tickets").update({"ticket_id": r["ticket_id"]}, {
                "status": "needs_check", "next_attempt_at": None,
                "error": "The send was interrupted (the API stopped); check the support inbox before resending."})
    for r in stale:
        log.error("Escalation %s was interrupted while sending; marked needs_check (not resent)", r["ticket_id"])
        metrics.inc("novashop_escalation_emails_total", result="interrupted", transport=settings.gmail_transport)
    return len(stale)


def resend(ticket_id: str) -> EscalationTicket:
    """After a person checked the inbox (needs_check) or fixed Gmail (failed): send the ticket again."""
    ticket_id = ticket_id.strip().upper()
    with escalations_store().transaction() as tx:
        rows = tx.table("tickets").find(ticket_id=ticket_id)
        if not rows:
            raise NotFoundError(f"Ticket {ticket_id} not found")
        if rows[0].get("status") not in ("needs_check", "failed"):
            raise ConflictError(f"Ticket {ticket_id} is {rows[0].get('status')}; only needs_check or failed "
                                "tickets are resent by hand.")
        tx.table("tickets").update({"ticket_id": ticket_id}, {"status": "queued", "next_attempt_at": None, "attempts": 0})
    retry_queued(force=True)
    return get_escalation(ticket_id)


def needs_check_count() -> int:
    if not escalations_store().exists():
        return 0
    with escalations_store().transaction() as tx:
        return sum(1 for r in tx.table("tickets").all() if r.get("status") == "needs_check")


def queued_count() -> int:
    if not escalations_store().exists():
        return 0
    with escalations_store().transaction() as tx:
        return sum(1 for r in tx.table("tickets").all() if r.get("status") == "queued")


def _to_ticket(row: dict) -> EscalationTicket:
    data = {k: row[k] for k in EscalationTicket.model_fields if k in row and row[k] is not None}
    data["attachments"] = [a.strip() for a in str(row.get("attachments") or "").split(",") if a.strip()]
    return EscalationTicket(**data)


def get_escalation(ticket_id: str) -> EscalationTicket:
    with escalations_store().transaction() as tx:
        rows = tx.table("tickets").find(ticket_id=ticket_id.strip().upper())
    if not rows:
        raise NotFoundError(f"Ticket {ticket_id} not found")
    return _to_ticket(rows[0])


def list_escalations(email: str | None = None) -> list[EscalationTicket]:
    with escalations_store().transaction() as tx:
        rows = tx.table("tickets").all()
    if email:
        rows = [r for r in rows if str(r.get("email", "")).lower() == email.strip().lower()]
    return [_to_ticket(r) for r in sorted(rows, key=lambda r: r["created_at"], reverse=True)]
