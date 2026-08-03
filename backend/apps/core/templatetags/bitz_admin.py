from django import template

from apps.core.text import mask_email as _mask_email

register = template.Library()


@register.filter(name="mask_email")
def mask_email(value: str | None) -> str:
    return _mask_email(value)
