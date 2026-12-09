from typing import Literal

from pydantic import BaseModel, Field


class EscalationRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", examples=["vignesh@example.com"])
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=5000)
    order_id: str | None = None
    conversation_id: str | None = None
    # files uploaded with POST /api/attachments; files sent in the same conversation are added too
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)


class EscalationTicket(BaseModel):
    ticket_id: str
    # queued = waiting for a (re)try; sending = an email is going out right now; failed = gave up;
    # needs_check = a send was cut off (crash) and may or may not have arrived: a person checks the inbox
    status: Literal["sent", "queued", "sending", "failed", "needs_check"]
    channel: Literal["gmail"] = "gmail"
    created_at: str
    expected_response: str
    attachments: list[str] = []  # file names emailed with the ticket
    attempts: int = 0  # email attempts so far (0 = Gmail was off when it was created)


class Attachment(BaseModel):
    """A file the customer attached in chat (PNG, JPG or PDF, max 5 MB)."""
    attachment_id: str
    filename: str
    content_type: Literal["image/png", "image/jpeg", "application/pdf"]
    size: int
    conversation_id: str | None = None
    created_at: str
