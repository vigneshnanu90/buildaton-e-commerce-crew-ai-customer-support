from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.actions import PendingAction
from app.schemas.cart import Cart, Product
from app.schemas.escalations import Attachment, EscalationTicket
from app.schemas.faqs import Faq
from app.schemas.orders import Order

AgentName = Literal["managing", "order", "support"]
AgentTool = Literal["cart", "orders_xlsx", "faq_docs", "gmail_escalation", "router", "safety_gate"]
SafetyCategory = Literal["invalid", "prompt_injection", "abuse", "pii"]


class OrderAttachment(BaseModel):
    type: Literal["order"] = "order"
    order: Order


class CartAttachment(BaseModel):
    type: Literal["cart"] = "cart"
    cart: Cart


class FaqAttachment(BaseModel):
    type: Literal["faq"] = "faq"
    faqs: list[Faq]  # with similarity scores when they came from a vector search
    match: Literal["strong", "weak", "none"] | None = None  # RAG verdict for the best match
    retrieval: Literal["vector", "keyword"] | None = None
    used: bool = True  # False when the agent's answer didn't come from these FAQs (they're only related)


class KnowledgeSavedAttachment(BaseModel):
    """A new question/answer the Support Agent added to the FAQ knowledge base."""
    type: Literal["knowledge_saved"] = "knowledge_saved"
    faq: Faq
    created: bool  # False = an equivalent question already existed, nothing added


class ConfirmActionAttachment(BaseModel):
    """Cancel/delete waiting for the customer: Confirm (POST /api/actions/{id}/confirm) or Keep (/decline)."""
    type: Literal["confirm_action"] = "confirm_action"
    action: PendingAction
    order: Order


class EscalationFormAttachment(BaseModel):
    type: Literal["escalation_form"] = "escalation_form"
    order_id: str | None = None


class EscalationTicketAttachment(BaseModel):
    type: Literal["escalation_ticket"] = "escalation_ticket"
    ticket: EscalationTicket
    duplicate: bool = False  # an open ticket for the same issue (< 24 h old): no new one was created


class ProductsAttachment(BaseModel):
    """Catalog products, e.g. in-stock substitutes from other brands for an out-of-stock product."""
    type: Literal["products"] = "products"
    products: list[Product]
    out_of_stock: Product | None = None  # the product these replace, when they are substitutes


ChatAttachment = Annotated[
    OrderAttachment | CartAttachment | FaqAttachment | EscalationFormAttachment | EscalationTicketAttachment
    | KnowledgeSavedAttachment | ProductsAttachment | ConfirmActionAttachment,
    Field(discriminator="type"),
]


class ChatRequest(BaseModel):
    conversation_id: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=4000)
    # files uploaded first with POST /api/attachments (PNG/JPG/PDF, max 5 MB each)
    attachment_ids: list[str] = Field(default_factory=list, max_length=3)


class TokenUsage(BaseModel):
    """LLM usage for one reply, summed over every agent turn (agents engine only)."""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    llm_calls: int = 0


class ChatResponse(BaseModel):
    message_id: str
    reply: str
    agent: AgentName  # which agent produced the answer
    tool: AgentTool | None = None  # which data source / action it used
    intent: str | None = None
    attachments: list[ChatAttachment] = []
    suggestions: list[str] = []
    engine: Literal["agents", "rules"] = "rules"  # who produced this reply
    route: list[str] = []  # agents that took part, in order, e.g. ["managing_agent", "order_agent"]
    safety: SafetyCategory | None = None  # set when the safety gate refused the message (no agent saw it)
    files: list[Attachment] = []  # the customer's attachments that came with this message
    usage: TokenUsage | None = None  # LLM tokens spent on this reply (None for the rules engine / safety gate)
