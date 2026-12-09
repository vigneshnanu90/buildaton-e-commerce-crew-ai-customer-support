from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.services import safety_service

router = APIRouter(prefix="/api/safety", tags=["Safety gate"])


class BlockedMessage(BaseModel):
    at: str
    conversation_id: str | None = None
    category: str
    rule: str
    excerpt: str = ""  # card numbers, SSNs, security codes and passwords masked


@router.get("/log", response_model=list[BlockedMessage], summary="Your chat messages the safety gate refused")
def blocked(limit: int = Query(50, ge=1, le=500)):
    return safety_service.list_blocked(limit)
