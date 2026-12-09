from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.orders import Order

OrderAction = Literal["cancel_order", "delete_order"]
ActionStatus = Literal["pending", "confirmed", "declined", "expired", "done"]


class ActionRequest(BaseModel):
    action: OrderAction
    order_id: str = Field(min_length=1)
    conversation_id: str | None = None


class PendingAction(BaseModel):
    """A cancel/delete that waits for the customer to press Confirm (chat), or a record of one done
    straight from the API (status "done"). Every row stays in the `actions` sheet as the action log."""
    action_id: str
    action: OrderAction
    order_id: str
    status: ActionStatus
    source: Literal["chat", "api"] = "chat"
    conversation_id: str | None = None
    created_at: str
    expires_at: str | None = None
    decided_at: str | None = None
    detail: str | None = None


class ActionResult(BaseModel):
    action: PendingAction
    order: Order | None = None  # the order after the change (None once deleted)
    message: str
