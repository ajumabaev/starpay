#!/usr/bin/env bash
set -euo pipefail
docker exec -i starpay-backend-1 python manage.py shell <<'PY'
from datetime import timedelta
from django.utils import timezone
from apps.core.models import AppConfigSingleton, BuyOrder
from apps.core.services import order_pending_ttl_minutes
from apps.core.tasks import expire_pending_buy_orders_task

cfg = AppConfigSingleton.objects.order_by("pk").first()
ttl = order_pending_ttl_minutes(cfg)
print("ttl_minutes", ttl)
cutoff = timezone.now() - timedelta(minutes=ttl)
stale = BuyOrder.objects.filter(
    status=BuyOrder.STATUS_PENDING_PAYMENT, created_at__lt=cutoff
).count()
print("stale_before", stale)
print("task_result", expire_pending_buy_orders_task())
stale2 = BuyOrder.objects.filter(
    status=BuyOrder.STATUS_PENDING_PAYMENT, created_at__lt=cutoff
).count()
print("stale_after", stale2)
PY