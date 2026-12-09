from fastapi import APIRouter, Query, status

from app.schemas.faqs import Faq, FaqCategory, FaqCreate, FaqSaveResult, KnowledgeStats
from app.services import faq_service

router = APIRouter(prefix="/api/faqs", tags=["FAQs (Support Agent · RAG)"])


@router.get("", response_model=list[Faq],
            summary="All FAQs, or a semantic (vector) search with a similarity score per match")
def search_faqs(q: str = Query("", description="Question or keywords; empty returns all"),
                category: FaqCategory | None = None):
    return faq_service.search_faqs(q, category)


@router.get("/stats", response_model=KnowledgeStats, summary="Knowledge base size and vector index status")
def stats():
    return faq_service.stats()


@router.post("", response_model=FaqSaveResult, status_code=status.HTTP_201_CREATED,
             summary="Add an approved question/answer to the knowledge base (skipped if an equivalent one "
                     "exists; 409 if it holds personal or order-specific details)")
def add_faq(body: FaqCreate):
    return faq_service.add_learned_faq(body)


@router.get("/pending", response_model=list[Faq], summary="Answers learned in chat that wait for review")
def pending():
    return faq_service.list_pending()


@router.post("/{faq_id}/approve", response_model=Faq,
             summary="Approve a learned answer: it is indexed and used in search from now on")
def approve_faq(faq_id: str):
    return faq_service.approve_learned_faq(faq_id)


@router.delete("/{faq_id}", response_model=Faq,
               summary="Reject a pending answer, or forget one that was learned from chat")
def delete_faq(faq_id: str):
    return faq_service.delete_learned_faq(faq_id)
