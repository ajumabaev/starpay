"""Premium Fragment quote parsing — gift page markup, not /premium landing."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from apps.core.exceptions import ClientError
from apps.core.fragment_client import _parse_premium_options_html, get_premium_price_quote


SAMPLE_PREMIUM_GIFT_HTML = """
<label class="tm-form-radio-item">
  <input type="radio" class="radio" name="months" value="12" checked>
  <div class="tm-form-radio-label">
    <div class="tm-radio-label">1 year<span class="tm-radio-label-badge">-52%</span></div>
    <div class="tm-value icon-before icon-ton">21<span class="mini-frac">.23</span></div>
    <div class="tm-radio-desc">&#036;28.99</div>
  </div>
</label>
<label class="tm-form-radio-item">
  <input type="radio" class="radio" name="months" value="6">
  <div class="tm-form-radio-label">
    <div class="tm-radio-label">6 months<span class="tm-radio-label-badge">-47%</span></div>
    <div class="tm-value icon-before icon-ton">11<span class="mini-frac">.71</span></div>
    <div class="tm-radio-desc">&#036;15.99</div>
  </div>
</label>
<label class="tm-form-radio-item">
  <input type="radio" class="radio" name="months" value="3">
  <div class="tm-form-radio-label">
    <div class="tm-radio-label">3 months<span class="tm-radio-label-badge">-20%</span></div>
    <div class="tm-value icon-before icon-gram">8<span class="mini-frac">.78</span></div>
    <div class="tm-radio-desc">&#036;11.99</div>
  </div>
</label>
"""


class ParsePremiumOptionsTests(TestCase):
    def test_parses_all_durations_including_gram_icon(self):
        options = _parse_premium_options_html(SAMPLE_PREMIUM_GIFT_HTML)
        by_months = {o["months"]: o for o in options}
        self.assertEqual(set(by_months), {3, 6, 12})
        self.assertEqual(by_months[12]["usd"], Decimal("28.99"))
        self.assertEqual(by_months[12]["ton"], Decimal("21.23"))
        self.assertEqual(by_months[3]["usd"], Decimal("11.99"))
        self.assertEqual(by_months[3]["ton"], Decimal("8.78"))

    def test_landing_page_without_form_returns_empty(self):
        self.assertEqual(_parse_premium_options_html("<main>Buy Premium for a User</main>"), [])


class GetPremiumPriceQuoteTests(TestCase):
    @patch("apps.core.fragment_client._run_with_client")
    def test_quote_wraps_client_result(self, run_with_client):
        run_with_client.return_value = {
            "usd": Decimal("28.990000"),
            "ton": Decimal("21.230000"),
        }
        quote = get_premium_price_quote(12)
        self.assertEqual(quote["usd"], Decimal("28.990000"))
        self.assertEqual(quote["ton"], Decimal("21.230000"))
        run_with_client.assert_called_once()
        self.assertTrue(run_with_client.call_args.kwargs.get("require_cookies"))

    def test_invalid_months_rejected(self):
        with self.assertRaises(ClientError) as ctx:
            get_premium_price_quote(1)
        self.assertEqual(ctx.exception.code, "AMOUNT_OUT_OF_RANGE")
