import base64

from apps.core.photo_urls import decode_inline_photo_data_url, svg_visual_fingerprint
from apps.core.user_profile_photo import placeholder_photo_revision


def test_decode_inline_svg_base64():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><circle fill="#5B9BD5"/></svg>'
    url = "data:image/svg+xml;base64," + base64.b64encode(svg).decode()
    decoded = decode_inline_photo_data_url(url)
    assert decoded is not None
    data, ct = decoded
    assert ct == "image/svg+xml"
    assert b"circle" in data


def test_decode_fragment_style_percent_encoded_base64():
    svg = b'<svg><text>A</text></svg>'
    b64 = base64.b64encode(svg).decode().replace("+", "%2B")
    url = "data:image/svg+xml;base64," + b64
    decoded = decode_inline_photo_data_url(url)
    assert decoded is not None
    assert b"</svg>" in decoded[0].lower()


def test_svg_fingerprint_changes_with_fill():
    a = b'<svg><circle fill="#111"/></svg>'
    b = b'<svg><circle fill="#222"/></svg>'
    assert svg_visual_fingerprint(a) != svg_visual_fingerprint(b)


def test_placeholder_revision_changes_with_name():
    svg_url = (
        "data:image/svg+xml;base64,"
        + base64.b64encode(b'<svg><text>A</text></svg>').decode()
    )

    class U:
        telegram_first_name = "Ann"
        telegram_last_name = ""
        telegram_username = ""

    class U2:
        telegram_first_name = "Bob"
        telegram_last_name = ""
        telegram_username = ""

    r1 = placeholder_photo_revision(U(), photo_url=svg_url)
    r2 = placeholder_photo_revision(U2(), photo_url=svg_url)
    assert r1 and r2 and r1 != r2