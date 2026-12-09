from fastapi import APIRouter, Query, status

from app.schemas.escalations import EscalationRequest, EscalationTicket
from app.services import escalation_service

router = APIRouter(prefix="/api/escalations", tags=["Escalations (Support Agent · Gmail)"])


@router.post("", response_model=EscalationTicket, status_code=status.HTTP_201_CREATED,
             summary="Hand the conversation to a human (emails the support inbox)")
def create_escalation(body: EscalationRequest):
    return escalation_service.create_escalation(body)


@router.get("", response_model=list[EscalationTicket], summary="List tickets")
def list_escalations(email: str | None = Query(None)):
    return escalation_service.list_escalations(email)


@router.post("/retry", summary="Email the queued tickets now (all of them with force=true, else those due)")
def retry_queued(force: bool = Query(False, description="Ignore the backoff delay")):
    return escalation_service.retry_queued(force)


@router.post("/{ticket_id}/resend", response_model=EscalationTicket,
             summary="Send a needs_check or failed ticket again, after a person checked the support inbox")
def resend(ticket_id: str):
    return escalation_service.resend(ticket_id)


@router.get("/{ticket_id}", response_model=EscalationTicket, summary="Get one ticket")
def get_escalation(ticket_id: str):
    return escalation_service.get_escalation(ticket_id)
