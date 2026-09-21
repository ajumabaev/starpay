"""Repair late-bound referred_by edges and claw back ill-gotten referral Stars."""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from apps.core.referral_repair import repair_invalid_referrals


class Command(BaseCommand):
    help = (
        "Find referred_by links where the 'referrer' is newer than the invitee "
        "(late-bind bug), clear those links, and claw back referral % / invitee-stage "
        "/ over-claimed invite-task Stars."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Actually clear links and claw back Stars (default is dry-run).",
        )

    def handle(self, *args, **options):
        dry_run = not bool(options.get("apply"))
        result = repair_invalid_referrals(dry_run=dry_run)
        self.stdout.write(json.dumps(result, indent=2, default=str))
        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"Dry-run only: {result['invalid_edges']} invalid edge(s). "
                    "Re-run with --apply to repair."
                )
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Repaired {result['invalid_edges']} invalid edge(s)."
                )
            )
