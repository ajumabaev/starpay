"""Read-only antifraud report: why a user was held, and who else got frozen automatically.

  python manage.py risk_report --telegram-id 8275294943
  python manage.py risk_report --auto --days 30
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from apps.core.models import (
    BuyOrder,
    CryptoOperation,
    RiskAssessment,
    RiskEvent,
    User,
    UserRiskProfile,
)


def _ts(value) -> str:
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if value else "—"


class Command(BaseCommand):
    help = "Read-only risk report for one user (--telegram-id) or all auto-freezes (--auto)."

    def add_arguments(self, parser):
        parser.add_argument("--telegram-id", type=int, default=None)
        parser.add_argument("--user-id", type=int, default=None)
        parser.add_argument("--auto", action="store_true", help="Summary of engine-caused freezes/holds")
        parser.add_argument("--days", type=int, default=30)
        parser.add_argument("--limit", type=int, default=40)

    def handle(self, *args, **opts):
        if opts["telegram_id"] or opts["user_id"]:
            self._user_report(opts)
        elif opts["auto"]:
            self._auto_report(opts)
        else:
            raise CommandError("Pass --telegram-id N, --user-id N or --auto")

    def _p(self, text: str = "") -> None:
        self.stdout.write(text)

    def _h(self, text: str) -> None:
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== {text} ==="))

    def _user_report(self, opts) -> None:
        qs = User.objects.all()
        user = (
            qs.filter(telegram_id=opts["telegram_id"]).first()
            if opts["telegram_id"]
            else qs.filter(pk=opts["user_id"]).first()
        )
        if user is None:
            raise CommandError("User not found")
        limit = opts["limit"]

        self._h(f"USER #{user.pk} tg={user.telegram_id} @{user.telegram_username or '—'}")
        self._p(
            f"blocked={user.is_blocked} money_ops_frozen={user.money_ops_frozen} "
            f"reward_frozen={user.reward_balance_frozen} nft_frozen={getattr(user, 'nft_inventory_frozen', False)} "
            f"joined={_ts(user.date_joined)} tz={user.timezone or '—'}"
        )
        p = UserRiskProfile.objects.filter(user=user).first()
        if p:
            self._p(
                f"score={p.risk_score} level={p.risk_level} override={p.manual_override_level or '—'} "
                f"| hold={p.risk_hold_active} code={p.risk_hold_code or '—'} at={_ts(p.risk_hold_at)} "
                f"reason={p.risk_hold_reason or '—'}"
            )
            self._p(
                f"rehab={p.rehab_required} settles={p.successful_money_settles}/{p.rehab_until_settles} "
                f"| bonus_bp={p.limit_bonus_bp} penalty_bp={p.limit_penalty_bp} "
                f"last_adjust={p.last_limit_adjust_on or '—'}"
            )

        self._h("History (RiskEvent, oldest first)")
        events = list(
            RiskEvent.objects.filter(user=user).select_related("actor").order_by("-created_at", "-id")[:limit]
        )
        if not events:
            self._p("(none)")
        for e in reversed(events):
            actor = f" by {e.actor.username}" if e.actor_id and e.actor else ""
            subject = (
                f" order={e.order_id}" if e.order_id else f" op={e.crypto_operation_id}" if e.crypto_operation_id else ""
            )
            self._p(
                f"{_ts(e.created_at)}  {e.event_type:<24} src={e.source or '—':<11} "
                f"code={e.code or '—'} score={e.risk_score if e.risk_score is not None else '—'} "
                f"{e.risk_level or ''}{subject}{actor}\n    {e.reason or ''}"
                + (f"\n    meta={e.metadata}" if e.metadata else "")
            )

        self._h("Non-allow engine decisions with score breakdown")
        rows = list(
            RiskAssessment.objects.filter(user=user)
            .exclude(decision=RiskAssessment.DECISION_ALLOW)
            .order_by("-created_at")[:limit]
        )
        if not rows:
            self._p("(none)")
        for a in reversed(rows):
            self._p(
                f"{_ts(a.created_at)}  {a.kind} {a.decision.upper()} score={a.risk_score} {a.risk_level} "
                f"codes={a.reason_codes} arm={a.arm_account_hold} amount_uzs={a.amount_uzs} — {a.reason}"
            )
            for f in a.factors or []:
                if isinstance(f, dict) and f.get("score"):
                    self._p(f"      {f.get('module'):<12} {f.get('score'):>3}  {'; '.join(f.get('reasons') or [])}")
            fp = a.fingerprint or {}
            if fp:
                self._p(
                    f"      fp: ip={fp.get('ip') or fp.get('client_ip') or '—'} new_ip={fp.get('new_ip')} "
                    f"unusual_device={fp.get('unusual_device')}"
                )

        self._h("Orders / operations frozen now")
        for o in BuyOrder.objects.filter(user=user, status=BuyOrder.STATUS_FROZEN).order_by("frozen_at"):
            self._p(f"order #{o.number} {_ts(o.frozen_at)} src={o.freeze_source} code={o.freeze_code} — {o.freeze_reason}")
        for c in CryptoOperation.objects.filter(user=user, status=CryptoOperation.STATUS_FROZEN).order_by("frozen_at"):
            self._p(
                f"op #{c.number} {c.op_type} {_ts(c.frozen_at)} src={c.freeze_source} code={c.freeze_code} — {c.freeze_reason}"
            )

    def _auto_report(self, opts) -> None:
        since = timezone.now() - timedelta(days=opts["days"])
        limit = opts["limit"]

        self._h("Active account holds")
        for p in UserRiskProfile.objects.filter(risk_hold_active=True).select_related("user"):
            self._p(f"tg={p.user.telegram_id} @{p.user.telegram_username or '—'} {_ts(p.risk_hold_at)} {p.risk_hold_code} — {p.risk_hold_reason}")

        self._h("Rehab / shrunk limits (leftovers after a hold)")
        for p in (
            UserRiskProfile.objects.filter(risk_hold_active=False)
            .filter(Q(rehab_required=True) | Q(limit_penalty_bp__lt=10000))
            .select_related("user")
        ):
            self._p(
                f"tg={p.user.telegram_id} score={p.risk_score} {p.risk_level} rehab={p.rehab_required} "
                f"settles={p.successful_money_settles}/{p.rehab_until_settles} penalty_bp={p.limit_penalty_bp}"
            )

        self._h(f"Engine hold/reject decisions last {opts['days']}d by reason code")
        decisions = RiskAssessment.objects.filter(
            decision__in=(RiskAssessment.DECISION_HOLD, RiskAssessment.DECISION_REJECT),
            created_at__gte=since,
        )
        codes: Counter = Counter()
        users_by_code: dict[str, set[int]] = {}
        for a in decisions.only("user_id", "reason_codes").iterator():
            for c in a.reason_codes or ["—"]:
                codes[c] += 1
                users_by_code.setdefault(c, set()).add(a.user_id)
        for c, n in codes.most_common():
            self._p(f"{c:<28} {n:>5} decisions, {len(users_by_code[c])} users")

        self._h(f"Auto freezes last {opts['days']}d (RiskEvent, source=risk_engine)")
        qs = (
            RiskEvent.objects.filter(
                created_at__gte=since,
                source="risk_engine",
                event_type__in=(
                    RiskEvent.TYPE_ACCOUNT_HOLD_ARMED,
                    RiskEvent.TYPE_ORDER_FROZEN,
                    RiskEvent.TYPE_OP_FROZEN,
                ),
            )
            .select_related("user")
            .order_by("-created_at")
        )
        for e in qs[:limit]:
            self._p(
                f"{_ts(e.created_at)}  tg={e.user.telegram_id} {e.event_type:<20} code={e.code} "
                f"score={e.risk_score} {e.risk_level} — {e.reason}"
            )

        self._h(f"Blocked attempts last {opts['days']}d (user tried, API refused)")
        attempts = (
            RiskEvent.objects.filter(created_at__gte=since, event_type=RiskEvent.TYPE_ATTEMPT_BLOCKED)
            .select_related("user")
            .order_by("-created_at")
        )
        by_key: Counter = Counter()
        for e in attempts.select_related(None).only("code", "metadata").iterator():
            by_key[(e.code, (e.metadata or {}).get("operation") or "other")] += int(
                (e.metadata or {}).get("attempts") or 1
            )
        for (code, op), n in by_key.most_common():
            self._p(f"{code:<24} {op:<22} {n:>5} attempts")
        for e in attempts[:limit]:
            meta = e.metadata or {}
            self._p(
                f"{_ts(e.created_at)}  tg={e.user.telegram_id} {meta.get('operation')} code={e.code} "
                f"x{meta.get('attempts') or 1}"
            )

        self._h(f"Frozen orders by code last {opts['days']}d")
        frozen = BuyOrder.objects.filter(frozen_at__gte=since)
        for code, n in Counter(frozen.values_list("freeze_code", flat=True)).most_common():
            self._p(f"{code or '—':<28} {n:>5}")
