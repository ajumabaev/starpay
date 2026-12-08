#!/usr/bin/env python3
"""Run on VPS via: python manage.py shell < scripts/vps_batch_fragment_r2_avatars.py

Syncs app-user avatars with raster sources (not Fragment data: placeholders).
"""
from __future__ import annotations

import os
import sys

# When piped into manage.py shell, Django is already configured.
from apps.core.models import User
from apps.core.telethon_gifts import clear_app_user_profile_photo_cache
from apps.core.user_profile_photo import _RASTER_SYNC_REVISION, sync_user_profile_photo

EXCLUDE_USERNAMES = frozenset(
    {
        "Shavkatov17022007",
        "Shokssat",
        "star_pay_service_support",
        "asadbek_d1v",
        "dimapidor1337",
    }
)


def _needs_raster_avatar(user) -> bool:
    from django.core.files.storage import default_storage

    raw = getattr(user, "profile_photo", None)
    if not raw:
        return True
    name = (getattr(raw, "name", None) or str(raw) or "").strip().lower()
    if not name:
        return True
    if name.endswith(".svg"):
        return True
    if name.endswith(".webp"):
        try:
            return not default_storage.exists(name)
        except Exception:  # noqa: BLE001
            return False
    return True


def main() -> int:
    only_missing = "--all" not in sys.argv
    qs = (
        User.objects.filter(is_superuser=False)
        .exclude(telegram_username="")
        .order_by("id")
    )
    ok = skipped = fail = 0
    for user in qs.iterator():
        uname = (user.telegram_username or "").strip().lstrip("@")
        if uname in EXCLUDE_USERNAMES:
            skipped += 1
            continue
        if only_missing and not _needs_raster_avatar(user):
            skipped += 1
            continue
        from apps.core.user_profile_photo import refresh_profile_photo_from_fragment_sync

        try:
            refresh_profile_photo_from_fragment_sync(int(user.id))
        except Exception:  # noqa: BLE001
            pass
        clear_app_user_profile_photo_cache(
            telegram_id=int(user.telegram_id or 0),
            username=user.telegram_username,
        )
        result = sync_user_profile_photo(int(user.id), _RASTER_SYNC_REVISION, source_url=None)
        if result.get("ok") and not result.get("skipped"):
            ok += 1
            print(f"ok user={user.pk} @{uname}")
        elif result.get("ok"):
            skipped += 1
            print(f"skip user={user.pk} @{uname} reason={result.get('reason')}")
        else:
            fail += 1
            print(f"fail user={user.pk} @{uname} error={result.get('error')}", file=sys.stderr)
    print(f"summary ok={ok} skipped={skipped} fail={fail}")
    return 1 if fail else 0


# manage.py shell does not set __main__ — always run when stdin-loaded.
main()