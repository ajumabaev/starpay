"""Privacy helpers for admin display."""

from __future__ import annotations


def mask_email(email: str | None) -> str:
    """Mask an email for admin display: alice@example.com -> al***@e***.com."""
    if not email:
        return "—"
    email = email.strip()
    if "@" not in email:
        return "***"
    local, _, domain = email.partition("@")

    if len(local) > 2:
        local_masked = f"{local[:2]}***"
    elif local:
        local_masked = f"{local[:1]}***"
    else:
        local_masked = "***"

    if "." in domain:
        name, _, tld = domain.rpartition(".")
        name_masked = f"{name[:1]}***" if name else "***"
        domain_masked = f"{name_masked}.{tld}"
    elif domain:
        domain_masked = f"{domain[:1]}***"
    else:
        domain_masked = "***"

    return f"{local_masked}@{domain_masked}"
