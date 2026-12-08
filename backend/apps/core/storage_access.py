"""Resolve Django storage backends for public library vs private bucket."""

from __future__ import annotations

from django.core.files.storage import Storage, storages


def get_public_storage() -> Storage:
    return storages["default"]


def get_private_storage() -> Storage:
    if "private" in storages.backends:
        return storages["private"]
    return storages["default"]