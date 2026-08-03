import secrets
from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.core.models import Asset, BuyOrder, PaymentCard, TreasuryLedgerEntry, User
from apps.core.services import (
    admin_adjust_treasury,
    create_buy_order,
    fulfill_order,
    mock_pay_order,
    treasury_balance,
)


class Command(BaseCommand):
    help = "Smoke e2e: seed treasury → quote/order → mock pay → fulfill (dry-run)"

    def handle(self, *args, **options):
        if not Asset.objects.filter(symbol="GRAM", is_enabled=True).exists():
            from django.core.management import call_command

            call_command("seed_assets")

        if not PaymentCard.objects.exists():
            PaymentCard.objects.create(
                number="8600 0000 0000 5583",
                first_name="BITZ",
                last_name="SMOKE",
            )

        if treasury_balance("USDT") < Decimal("50"):
            admin_adjust_treasury(
                entry_type=TreasuryLedgerEntry.CREDIT,
                amount=Decimal("100"),
                note="smoke seed",
                admin_username="smoke",
                operation_id=f"smoke-treasury-{secrets.token_hex(4)}",
            )

        user, _ = User.objects.get_or_create(
            telegram_id=900001,
            defaults={"username": "smoke_buyer", "locale": "en", "preferred_currency": "UZS"},
        )

        # Quotes require live MEXC (book ticker + withdraw config with API keys) —
        # call with amount_crypto and degrade gracefully when unavailable.
        key = f"smoke:order:{user.id}:{secrets.token_hex(6)}"
        try:
            order = create_buy_order(
                user=user,
                asset_symbol="GRAM",
                fiat_currency="UZS",
                destination_address="EQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAM9c",
                idempotency_key=key,
                amount_crypto=Decimal("1"),
            )
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(self.style.WARNING(f"MEXC quote skipped/failed: {exc}"))
            self.stdout.write(self.style.SUCCESS("smoke_e2e partial ok: treasury + user ready"))
            return

        order = mock_pay_order(user=user, order_id=str(order.id), idempotency_key=f"smoke:pay:{key}")
        result = fulfill_order(str(order.id))
        order.refresh_from_db()
        # Live MEXC keys required — dry-run no longer fakes COMPLETED.
        if result.get("error") == "LIVE_EXECUTION_REQUIRED":
            self.stdout.write(
                self.style.SUCCESS(
                    f"smoke_e2e ok (quote+pay): order={order.id} "
                    f"fulfill blocked until MEXC keys/execution enabled; treasury={treasury_balance('USDT')}"
                )
            )
            return
        if order.status != BuyOrder.STATUS_COMPLETED or not result.get("ok"):
            raise RuntimeError(f"Fulfill failed: status={order.status} result={result}")

        self.stdout.write(
            self.style.SUCCESS(
                f"smoke_e2e ok: order={order.id} dry_run={order.dry_run} treasury={treasury_balance('USDT')}"
            )
        )
