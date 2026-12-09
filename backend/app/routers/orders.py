from fastapi import APIRouter, Query, status

from app.schemas.orders import Order, OrderCreate, OrderUpdate
from app.services import orders_service

router = APIRouter(prefix="/api/orders", tags=["Orders (Order Agent · xlsx)"])


@router.get("", response_model=list[Order], summary="List orders, newest first")
def list_orders():
    return orders_service.list_orders()


@router.get("/{order_id}", response_model=Order, summary="Get one order with its timeline")
def get_order(order_id: str):
    return orders_service.get_order(order_id)


@router.post("", response_model=Order, status_code=status.HTTP_201_CREATED, summary="Place an order")
def create_order(body: OrderCreate):
    return orders_service.create_order(body)


@router.put("/{order_id}", response_model=Order, summary="Update status, ETA, quantity or address")
def update_order(order_id: str, body: OrderUpdate):
    return orders_service.update_order(order_id, body)


@router.delete("/{order_id}", response_model=Order,
               summary="Cancel an order (default) or delete it from the workbook (hard=true)")
def delete_order(order_id: str, hard: bool = Query(False, description="Remove the rows instead of cancelling")):
    return orders_service.delete_order(order_id) if hard else orders_service.cancel_order(order_id)
