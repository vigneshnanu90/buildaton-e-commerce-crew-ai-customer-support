import asyncio

from fastapi import APIRouter, Query, status

from app.config import get_settings
from app.schemas.actions import ActionRequest, ActionResult, PendingAction
from app.services import actions_service

router = APIRouter(prefix="/api/actions", tags=["Order actions (confirm before cancel/delete)"])


@router.post("", response_model=PendingAction, status_code=status.HTTP_201_CREATED,
             summary="Ask to cancel or delete an order: nothing changes until it is confirmed")
def request_action(body: ActionRequest):
    return actions_service.request(body.action, body.order_id, body.conversation_id)[0]


async def _remember(result: ActionResult) -> None:
    """Tell the agents' conversation memory what the customer decided, so a follow-up question
    ("is it cancelled?") is answered right."""
    conversation_id = result.action.conversation_id
    if conversation_id and get_settings().use_agents:
        from app.agents.runner import conversations
        await conversations.append(conversation_id, ("assistant", f"[{result.message}]"))


@router.post("/{action_id}/confirm", response_model=ActionResult, summary="Confirm: cancel or delete the order now")
async def confirm(action_id: str):
    result = await asyncio.to_thread(actions_service.confirm, action_id)
    await _remember(result)
    return result


@router.post("/{action_id}/decline", response_model=ActionResult, summary="Keep the order: nothing changes")
async def decline(action_id: str):
    result = await asyncio.to_thread(actions_service.decline, action_id)
    await _remember(result)
    return result


@router.get("", response_model=list[PendingAction], summary="Action log: every cancel/delete, newest first")
def list_actions(limit: int = Query(100, ge=1, le=1000)):
    return actions_service.list_actions(limit)
