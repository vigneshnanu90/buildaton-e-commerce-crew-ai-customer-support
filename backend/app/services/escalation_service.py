"""Human escalation: save a ticket to escalations.xlsx and email the support inbox through Gmail.

- The email goes through a Gmail MCP server by default (GMAIL_TRANSPORT=mcp, app/services/gmail_mcp.py),
  or straight to smtp.gmail.com with an app password (GMAIL_TRANSPORT=smtp).
- Without an inbox (SUPPORT_INBOX / GMAIL_USER), or when sending fails, the ticket is saved as "queued".
- Files the customer attached in the conversation (upload_service) go with the email as attachments.
- Duplicates are refused: a second ticket for the same issue within
  ESCALATION_DEDUPE_HOURS (24 h) raises DuplicateEscalationError with the open ticket. The issue is the
  order ID when there is one, otherwise the subject (case, spaces and punctuation ignored).
"""

import logging
import re
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from app.config import get_settings
from app.errors import DuplicateEscalationError, NotFoundError
from app.schemas.escalations import EscalationRequest, EscalationTicket
from app.services import gmail_mcp, upload_service
from app.services.upload_service import StoredFile
from app.storage.stores import escalations_store
from app.utils import digits, now_iso, parse_iso

log = logging.getLogger(__name__)
EXPECTED_RESPONSE = "within 24 hours"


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
    status, error = "queued", None
    if settings.gmail_enabled:
        try:
            _send(ticket_id, req, files)
            status = "sent"
        except Exception as e:  # keep the ticket even if email fails
            log.warning("Gmail escalation %s failed (%s): %s", ticket_id, settings.gmail_transport, e)
            error = str(e)[:500]

    ticket = EscalationTicket(ticket_id=ticket_id, status=status, created_at=now_iso(),
                              expected_response=EXPECTED_RESPONSE, attachments=[f.filename for f in files])
    row = {**req.model_dump(exclude={"attachment_ids"}), **ticket.model_dump(), "error": error,
           "attachments": ", ".join(ticket.attachments) or None}
    with escalations_store().transaction() as tx:
        tx.table("tickets").append(row)
    upload_service.mark_sent(files, ticket_id)
    return ticket


def _to_ticket(row: dict) -> EscalationTicket:
    data = {k: row[k] for k in EscalationTicket.model_fields if k in row}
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
