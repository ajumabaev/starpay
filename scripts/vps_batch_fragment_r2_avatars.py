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


def main() -> int:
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


if __name__ == "__main__":
    raise SystemExit(main())