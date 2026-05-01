from typing import List, Optional
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _
from ninja import Router

from .models import Card, Transaction
from .schemas import CardOut, TransactionOut

router = Router(tags=["Wallet"])


def _mask_card(number: str) -> str:
    if "🔒" in number:
        return number
    raw = number.replace(" ", "").replace("-", "")
    return "**** **** **** " + raw[-4:] if len(raw) >= 4 else "**** **** **** ****"


@router.get("/card/", response={200: CardOut, 404: dict})
def get_active_card(request: HttpRequest):
    """GET /api/wallet/card/ — returns the currently active payment card."""
    card = Card.get_active_round_robin()
    if not card:
        return 404, {"detail": str(_("No active payment card available."))}

    return 200, CardOut(
        number_masked=_mask_card(card.number),
        holder_name=card.name(),
        is_active=card.is_active,
    )


@router.get("/transactions/", response={200: List[TransactionOut], 401: dict})
def list_transactions(request: HttpRequest):
    """GET /api/wallet/transactions/ — returns the authenticated user's transactions."""
    txs = Transaction.objects.filter(user=request.user).order_by('-created_at')
    return [
        TransactionOut(
            external_id=t.external_id,
            amount=float(t.amount),
            method=t.method,
            status=t.status,
            created_at=t.created_at,
            confirmed_at=t.confirmed_at or t.created_at,
        )
        for t in txs
    ]
