from decimal import Decimal
import hashlib
import mimetypes
import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone as django_timezone
from django.utils.translation import gettext_lazy as _

from .crypto import decrypt_text, encrypt_text


IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "avif"}
VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "mkv"}

# TON-blockchain addresses (GRAM is the native coin after the rebrand).
TON_NATIVE_ADDRESS = "EQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAM9c"
USDT_JETTON_ADDRESS = "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"


class MediaKind(models.TextChoices):
    IMAGE = "image", _("Image")
    VIDEO = "video", _("Video")
    FILE = "file", _("File")


def detect_media_kind(name: str, mime: str = "") -> str:
    ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()
    if ext in IMAGE_EXTENSIONS or (mime or "").startswith("image/"):
        return MediaKind.IMAGE
    if ext in VIDEO_EXTENSIONS or (mime or "").startswith("video/"):
        return MediaKind.VIDEO
    return MediaKind.FILE


class MediaAsset(models.Model):
    """Central media library — one stored file/URL; domain models attach via FK."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=128, blank=True, default="")
    kind = models.CharField(
        max_length=8,
        choices=MediaKind.choices,
        default=MediaKind.IMAGE,
        db_index=True,
        editable=False,
    )
    file = models.FileField(upload_to="library/%Y/%m/", blank=True, null=True, max_length=512)
    external_url = models.URLField(max_length=512, blank=True, default="")
    sha256 = models.CharField(max_length=64, blank=True, default="", db_index=True, editable=False)
    mime_type = models.CharField(max_length=100, blank=True, default="", editable=False)
    size_bytes = models.PositiveBigIntegerField(default=0, editable=False)
    width = models.PositiveIntegerField(null=True, blank=True, editable=False)
    height = models.PositiveIntegerField(null=True, blank=True, editable=False)
    is_validated = models.BooleanField(default=False, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_media_assets",
        editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Media asset"
        verbose_name_plural = "Media assets"
        constraints = [
            models.UniqueConstraint(
                fields=["sha256"],
                condition=~models.Q(sha256=""),
                name="core_mediaasset_unique_sha256",
            ),
        ]

    def __str__(self) -> str:
        return self.title or self.original_name or str(self.id)

    @property
    def original_name(self) -> str:
        return (self.file.name or "").rsplit("/", 1)[-1] if self.file else ""

    @property
    def extension(self) -> str:
        name = self.original_name or self.external_url
        return name.rsplit(".", 1)[-1].lower() if "." in name else ""

    @property
    def url(self) -> str:
        if self.file and self.file.name:
            from config.storage_backends import stored_media_public_url

            pub = stored_media_public_url(self.file.name)
            if pub:
                return pub
            try:
                return self.file.url
            except ValueError:
                return ""
        return self.external_url or ""

    def _release_file_after_read(self) -> None:
        """Rewind or close after reading file bytes.

        TemporaryUploadedFile deletes its backing /tmp path on close(), which breaks
        a subsequent FileField save if metadata was computed first.
        """
        if not self.file:
            return
        if getattr(self.file, "_committed", True):
            try:
                self.file.close()
            except Exception:  # noqa: BLE001
                pass
        else:
            try:
                self.file.seek(0)
            except (AttributeError, OSError, ValueError):
                pass

    def compute_metadata(self) -> None:
        if not self.file:
            self.sha256 = ""
            self.size_bytes = 0
            self.mime_type = ""
            self.width = None
            self.height = None
            self.kind = detect_media_kind(self.external_url)
            self.is_validated = bool(self.external_url)
            return

        digest = hashlib.sha256()
        self.file.open("rb")
        try:
            for chunk in self.file.chunks():
                digest.update(chunk)
        finally:
            self._release_file_after_read()
        self.sha256 = digest.hexdigest()
        self.size_bytes = self.file.size or 0
        guessed, _ = mimetypes.guess_type(self.file.name)
        self.mime_type = guessed or ""
        self.kind = detect_media_kind(self.file.name, self.mime_type)
        if self.kind == MediaKind.IMAGE and self.extension != "svg":
            try:
                from PIL import Image

                self.file.open("rb")
                try:
                    with Image.open(self.file) as img:
                        self.width, self.height = img.size
                finally:
                    self._release_file_after_read()
            except Exception:
                self.is_validated = False
                return
        self.is_validated = self.size_bytes > 0

    def find_duplicate(self) -> "MediaAsset | None":
        if not self.sha256:
            return None
        return MediaAsset.objects.filter(sha256=self.sha256).exclude(pk=self.pk).first()

    def save(self, *args, **kwargs):
        skip_metadata = kwargs.pop("skip_metadata", False)
        file_changed = True
        if self.pk:
            previous = MediaAsset.objects.filter(pk=self.pk).values("file", "external_url").first()
            if previous is not None:
                file_changed = previous["file"] != (self.file.name if self.file else "") or previous[
                    "external_url"
                ] != self.external_url
        if file_changed and not skip_metadata:
            if not self.sha256 or not self.size_bytes:
                self.compute_metadata()
            elif self.file and not self.mime_type:
                guessed, _ = mimetypes.guess_type(self.file.name)
                self.mime_type = guessed or ""
                self.kind = detect_media_kind(self.file.name, self.mime_type)
                self.is_validated = self.size_bytes > 0
        if not self.title:
            self.title = (self.original_name or self.external_url or str(self.id))[:128]
        super().save(*args, **kwargs)


class User(AbstractUser):
    """App user.

    ``username`` is immutable login id (``tg_<id>``), set once.
    Telegram profile fields update whenever Telegram sends new values.
    Django ``first_name`` / ``last_name`` are unused for Telegram identity.
    """

    telegram_id = models.BigIntegerField(unique=True, null=True, blank=True)
    telegram_username = models.CharField(max_length=64, blank=True, default="")
    telegram_first_name = models.CharField(max_length=150, blank=True, default="")
    telegram_last_name = models.CharField(max_length=150, blank=True, default="")
    telegram_photo_revision = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Fingerprint of the current Telegram userpic (empty = none).",
    )
    profile_photo = models.FileField(
        upload_to="users/avatars/",
        blank=True,
        null=True,
        max_length=512,
    )
    profile_photo_updated_at = models.DateTimeField(null=True, blank=True)
    locale = models.CharField(max_length=5, default="en")
    timezone = models.CharField(max_length=64, default="UTC")
    preferred_currency = models.CharField(max_length=3, default="USD")
    THEME_SYSTEM = "system"
    THEME_LIGHT = "light"
    THEME_DARK = "dark"
    THEME_MODE_CHOICES = (
        (THEME_SYSTEM, _("System")),
        (THEME_LIGHT, _("Light")),
        (THEME_DARK, _("Dark")),
    )
    theme_mode = models.CharField(
        max_length=8,
        choices=THEME_MODE_CHOICES,
        default=THEME_SYSTEM,
    )
    is_blocked = models.BooleanField(default=False)
    bot_blocked = models.BooleanField(default=False)
    bot_blocked_at = models.DateTimeField(null=True, blank=True)
    last_bot_interaction_at = models.DateTimeField(null=True, blank=True)
    last_miniapp_at = models.DateTimeField(null=True, blank=True)
    money_ops_frozen = models.BooleanField(default=False)
    reward_balance_frozen = models.BooleanField(default=False)
    nft_inventory_frozen = models.BooleanField(default=False)
    # Privacy: default True = transparent (appear in public surfaces).
    privacy_transparent = models.BooleanField(default=True)
    privacy_show_channel = models.BooleanField(default=True)
    privacy_show_leaderboard = models.BooleanField(default=True)
    privacy_show_purchases_stars = models.BooleanField(default=True)
    privacy_show_purchases_premium = models.BooleanField(default=True)
    privacy_show_purchases_gifts = models.BooleanField(default=True)
    privacy_show_purchases_nft = models.BooleanField(default=True)
    onboarding_pages_visited = models.JSONField(
        default=list,
        blank=True,
        help_text="Page ids where onboarding flow was completed or skipped.",
    )
    onboarding_elements_seen = models.JSONField(
        default=list,
        blank=True,
        help_text="Onboarding element ids the user has seen.",
    )
    # Reserved for future multi-asset wallet feature (not used in buy-flow MVP).
    balance_usdt = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("0"))
    referred_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="referrals",
    )
    # First-touch marketing / deep-link source (e.g. ?start=instagram). Not referral.
    acquisition_source = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    acquisition_source_at = models.DateTimeField(null=True, blank=True)
    # First successful PWA / home-screen install. Visible only in StarPay admin.
    pwa_installed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    pwa_install_source = models.CharField(max_length=64, blank=True, default="", db_index=True)
    pwa_install_platform = models.CharField(max_length=16, blank=True, default="", db_index=True)
    # Last surface the client opened: installed app, Telegram Mini App, or browser.
    last_client_channel = models.CharField(max_length=16, blank=True, default="", db_index=True)
    last_client_channel_at = models.DateTimeField(null=True, blank=True)
    last_pwa_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_browser_at = models.DateTimeField(null=True, blank=True, db_index=True)

    def __str__(self) -> str:
        full = f"{(self.telegram_first_name or '').strip()} {(self.telegram_last_name or '').strip()}".strip()
        if full:
            return full
        uname = (self.telegram_username or "").strip()
        if uname:
            return f"@{uname}"
        if self.telegram_id:
            return f"tg:{self.telegram_id}"
        return self.username or f"user:{self.pk}"


class AppConfigSingleton(models.Model):
    singleton_key = models.CharField(max_length=32, default="default", unique=True)
    bot_token_encrypted = models.TextField(blank=True, default="")
    bot_username = models.CharField(max_length=64, blank=True, default="")
    bot_enabled = models.BooleanField(default=False)

    # Pricing: fiat ↔ USD, then USD≈USDT for the MEXC JIT buy.
    usd_uzs_rate = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("12500"),
        help_text="How many UZS equal 1 USD (synced from CBU).",
    )
    usd_rub_rate = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("90"),
        help_text="How many RUB equal 1 USD (synced from CBR).",
    )
    buy_margin_percent = models.PositiveSmallIntegerField(
        default=3,
        help_text="Stars markup on Fragment USDT cost. 3 = +3%. Ignored when fixed price is on.",
    )
    buy_price_fixed_stars = models.BooleanField(
        default=False,
        help_text="When True, charge stars_usd_per_star × quantity (USD) instead of margin %.",
    )
    stars_usd_per_star = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Fixed USD price for one Star (Stars product). Required when fixed is on.",
    )
    stars_uzs_per_star = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Fixed UZS price for one Star (synced with USD via FX rate).",
    )
    buy_margin_percent_premium = models.PositiveSmallIntegerField(
        default=3,
        help_text="Premium markup on Fragment USDT cost. 3 = +3%. Ignored when fixed price is on.",
    )
    buy_price_fixed_premium = models.BooleanField(
        default=False,
        help_text="When True, charge premium_usd_price_{3,6,12} instead of margin %.",
    )
    premium_usd_price_1 = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="USD price for 1 month Premium. Manual fulfill; hidden from the shop while 0.",
    )
    premium_uzs_price_1 = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="UZS price for 1 month Premium (synced with USD via FX rate). Hidden while 0.",
    )
    premium_usd_price_3 = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Fixed USD price for 3 months Premium. Required when fixed is on.",
    )
    premium_uzs_price_3 = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Fixed UZS price for 3 months Premium (synced with USD via FX rate).",
    )
    premium_usd_price_6 = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Fixed USD price for 6 months Premium. Required when fixed is on.",
    )
    premium_uzs_price_6 = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Fixed UZS price for 6 months Premium (synced with USD via FX rate).",
    )
    premium_usd_price_12 = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Fixed USD price for 12 months Premium. Required when fixed is on.",
    )
    premium_uzs_price_12 = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Fixed UZS price for 12 months Premium (synced with USD via FX rate).",
    )
    buy_margin_percent_gifts = models.PositiveSmallIntegerField(
        default=3,
        help_text="Gifts markup on Fragment/Stars USDT cost. 3 = +3%. Ignored when fixed price is on.",
    )
    buy_price_fixed_gifts = models.BooleanField(
        default=False,
        help_text="When True, charge gifts_usd_per_star × gift star_count (USD) instead of margin %.",
    )
    gifts_usd_per_star = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Fixed USD price for one Star when pricing gifts. Required when fixed is on.",
    )
    gifts_uzs_per_star = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Fixed UZS price for one Star when pricing gifts (synced with USD via FX rate).",
    )
    buy_margin_percent_nft = models.PositiveSmallIntegerField(
        default=3,
        help_text="NFT catalog markup on collectible resale Stars→USDT cost. 3 = +3%. Ignored when fixed.",
    )
    buy_price_fixed_nft = models.BooleanField(
        default=False,
        help_text="When True, charge nft_usd_per_star × listing stars_price (USD) instead of margin %.",
    )
    nft_usd_per_star = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
        help_text="Fixed USD price for one Star when pricing NFT resales. Required when fixed is on.",
    )
    nft_uzs_per_star = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Fixed UZS price for one Star when pricing NFT resales (synced with USD via FX rate).",
    )
    nft_catalog_enabled = models.BooleanField(
        default=False,
        help_text="When False, NFT list/detail API returns empty / unavailable.",
    )
    nft_collections = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Optional bootstrap allowlist used only when auto-discovery cache is empty. "
            "Once Telegram sync discovers collections, those IDs are used automatically. "
            "One long integer per line. Not TON addresses."
        ),
    )
    fragment_send_anonymous = models.BooleanField(
        default=True,
        help_text="Hide sender on Fragment Stars/Premium purchases (show_sender=0).",
    )
    gifts_use_monitor_account = models.BooleanField(
        default=True,
        help_text="When True, gift catalog/send uses the HUMO monitor Telethon session.",
    )
    # User-owned NFT custody marketplace (deposit → inventory → list on /nfts).
    nft_inventory_enabled = models.BooleanField(
        default=False,
        help_text="Enable user NFT inventory + marketplace (custody account required).",
    )
    nft_custody_use_gift_ops_account = models.BooleanField(
        default=True,
        help_text=(
            "When True, NFT custody (deposits/withdraws) uses the gift-ops session "
            "(or monitor when gifts_use_monitor_account is on). When False, use a "
            "dedicated Account with nft_custody=True."
        ),
    )
    nft_list_min_stars = models.PositiveIntegerField(
        default=1,
        help_text="Minimum Stars price when listing an NFT for sale.",
    )
    nft_list_max_stars = models.PositiveIntegerField(
        default=1_000_000,
        help_text="Maximum Stars price when listing an NFT for sale.",
    )
    nft_withdraw_fee_stars = models.PositiveIntegerField(
        default=25,
        help_text="Stars fee debited from the owner when withdrawing an NFT to Telegram.",
    )
    nft_sale_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1.00"),
        help_text="Platform fee on inventory NFT sales (% of list price). Default 1%%.",
    )
    nft_sale_fee_min_stars = models.PositiveIntegerField(
        default=1,
        help_text="Minimum platform fee (Stars) on inventory NFT sales.",
    )
    stonfi_slippage = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal("0.01"),
        help_text="Price pad over the live MEXC ask (0.01 = 1%).",
    )
    quote_ttl_seconds = models.PositiveIntegerField(default=60)
    order_pending_ttl_minutes = models.PositiveIntegerField(
        default=30,
        help_text="Auto-cancel pending_payment buy orders older than this many minutes. Default 30.",
    )
    stars_volume_discounts = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Cached Stars volume tiers (auto-built from max %% + packages). "
            "Prefer stars_volume_max_percent in admin."
        ),
    )
    stars_volume_max_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        help_text=(
            "Max Stars volume discount %% (0–50). When > 0, tiers are auto-spread across "
            "enabled Stars packages from 0% (smallest) to this max (largest), step ~0.5."
        ),
    )
    premium_volume_discounts = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Premium volume tiers for 3 / 6 / 12 months: [{min_qty, percent}, ...]. "
            "percent 0–50."
        ),
    )

    buy_uzs_enabled = models.BooleanField(default=True)
    buy_rub_enabled = models.BooleanField(default=False)
    buy_usd_enabled = models.BooleanField(default=False)

    support_url = models.URLField(blank=True, default="")
    community_url = models.URLField(blank=True, default="")
    maintenance_mode = models.BooleanField(default=False)
    # Future features (wallet / multi-asset) — flags ready, UI gated.
    wallet_enabled = models.BooleanField(default=False)

    # Referral rewards (% of purchased Stars → STARS reward balance).
    referral_enabled = models.BooleanField(default=True)
    spend_gifts_enabled = models.BooleanField(
        default=False,
        help_text="When True, Mini App home shows daily spend→gift reward carousel.",
    )
    giveaway_tickets_enabled = models.BooleanField(
        default=True,
        help_text=(
            "When True, completed BuyOrders accrue giveaway tickets toward the "
            "spend threshold (UZS)."
        ),
    )
    giveaway_ticket_spend_uzs = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("5000.00"),
    )
    prize_leaderboard_enabled = models.BooleanField(default=False)
    referral_prize_leaderboard_enabled = models.BooleanField(
        default=False,
        help_text=(
            "When True, Mini App /rating shows the weekly referral contest "
            "(distinct prizes from the buyer prize board)."
        ),
    )
    referral_referrer_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("5"),
    )
    referral_invitee_percent_1 = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("1"),
    )
    referral_invitee_percent_2 = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("2"),
    )
    referral_invitee_percent_3 = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("3"),
    )
    reward_withdraw_enabled = models.BooleanField(default=True)

    # External payment methods (admin toggles; P2P is always on when a PaymentCard exists).
    pay_click_enabled = models.BooleanField(default=False)
    pay_payme_enabled = models.BooleanField(default=False)
    pay_whop_enabled = models.BooleanField(default=False)
    pay_prime_enabled = models.BooleanField(default=False)

    # Method checkout fees (% on top of book amount_fiat). Card default 0; Click/Payme default 5.
    pay_p2p_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Extra %% charged on P2P card checkout (on top of order amount). Default 0.",
    )
    pay_click_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("5"),
        help_text="Extra %% charged on Click (inPAY) checkout. Default 5.",
    )
    pay_payme_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("5"),
        help_text="Extra %% charged on Payme (inPAY) checkout. Default 5.",
    )
    pay_whop_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Extra %% charged on Whop card checkout. Default 0.",
    )
    pay_prime_fee_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        help_text="Extra %% charged on PrimePayments checkout. Default 0.",
    )

    inpay_merchant_id = models.CharField(max_length=64, blank=True, default="")
    inpay_merchant_token_encrypted = models.TextField(blank=True, default="")
    inpay_webhook_secret_encrypted = models.TextField(blank=True, default="")

    whop_company_id = models.CharField(max_length=128, blank=True, default="")
    whop_api_key_encrypted = models.TextField(blank=True, default="")
    whop_webhook_secret_encrypted = models.TextField(blank=True, default="")

    prime_project_id = models.CharField(max_length=128, blank=True, default="")
    prime_secret1_encrypted = models.TextField(blank=True, default="")
    prime_secret2_encrypted = models.TextField(blank=True, default="")

    # Ops alerts: Telegram username (no @). Chat id is cached only for the matching username.
    ops_alert_telegram_username = models.CharField(max_length=64, blank=True, default="")
    ops_alert_telegram_id = models.BigIntegerField(null=True, blank=True, default=None)
    ops_alert_resolved_for = models.CharField(max_length=64, blank=True, default="")

    # Successful-order notifications to a group/channel (bot must be admin with post rights).
    order_notify_chat = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Telegram group/channel: @username, -100… id, or t.me link.",
    )
    order_notify_chat_id = models.BigIntegerField(null=True, blank=True, default=None)
    order_notify_resolved_for = models.CharField(max_length=128, blank=True, default="")
    order_notify_status = models.CharField(max_length=200, blank=True, default="")

    # Antifraud / AML risk engine (hidden limits; UX Asset bounds stay separate).
    risk_engine_enabled = models.BooleanField(
        default=True,
        help_text="When True, post-payment fulfillment goes through the risk engine.",
    )
    risk_hold_amount_uzs = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("400000"),
        help_text="Amounts at/above this UZS may be held for new/low-history accounts.",
    )
    risk_new_account_hours = models.PositiveIntegerField(
        default=24,
        help_text="Account younger than this many hours counts as new for risk scoring.",
    )
    risk_limits = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Optional per-level overrides: "
            '{ "LOW": { "max_order_uzs": "...", "max_withdraw_stars": "...", '
            '"max_topup_uzs": "...", "daily_volume_uzs": "...", "auto_fulfill": true }, ... }'
        ),
    )

    config_version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def bot_token(self) -> str:
        return decrypt_text(self.bot_token_encrypted) if self.bot_token_encrypted else ""

    def set_bot_token(self, value: str) -> None:
        self.bot_token_encrypted = encrypt_text(value) if value else ""

    @property
    def inpay_merchant_token(self) -> str:
        return decrypt_text(self.inpay_merchant_token_encrypted) if self.inpay_merchant_token_encrypted else ""

    def set_inpay_merchant_token(self, value: str) -> None:
        self.inpay_merchant_token_encrypted = encrypt_text(value) if value else ""

    @property
    def inpay_webhook_secret(self) -> str:
        return decrypt_text(self.inpay_webhook_secret_encrypted) if self.inpay_webhook_secret_encrypted else ""

    def set_inpay_webhook_secret(self, value: str) -> None:
        self.inpay_webhook_secret_encrypted = encrypt_text(value) if value else ""

    @property
    def whop_api_key(self) -> str:
        return decrypt_text(self.whop_api_key_encrypted) if self.whop_api_key_encrypted else ""

    def set_whop_api_key(self, value: str) -> None:
        self.whop_api_key_encrypted = encrypt_text(value) if value else ""

    @property
    def whop_webhook_secret(self) -> str:
        return decrypt_text(self.whop_webhook_secret_encrypted) if self.whop_webhook_secret_encrypted else ""

    def set_whop_webhook_secret(self, value: str) -> None:
        self.whop_webhook_secret_encrypted = encrypt_text(value) if value else ""

    @property
    def prime_secret1(self) -> str:
        return decrypt_text(self.prime_secret1_encrypted) if self.prime_secret1_encrypted else ""

    def set_prime_secret1(self, value: str) -> None:
        self.prime_secret1_encrypted = encrypt_text(value) if value else ""

    @property
    def prime_secret2(self) -> str:
        return decrypt_text(self.prime_secret2_encrypted) if self.prime_secret2_encrypted else ""

    def set_prime_secret2(self, value: str) -> None:
        self.prime_secret2_encrypted = encrypt_text(value) if value else ""

    def bump_version(self) -> None:
        self.config_version = int(self.config_version or 0) + 1

    def is_runnable(self) -> bool:
        return bool(self.bot_enabled and self.bot_token)

    def __str__(self) -> str:
        return "StarPay"


class DepositGiftGuideFrame(models.Model):
    """Ordered carousel frame for the NFT deposit guide (AppConfig singleton)."""

    app_config = models.ForeignKey(
        AppConfigSingleton,
        on_delete=models.CASCADE,
        related_name="deposit_gift_guide_frames",
    )
    media = models.ForeignKey(
        MediaAsset,
        on_delete=models.PROTECT,
        related_name="deposit_gift_guide_frames",
    )
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "pk"]
        verbose_name = "Deposit gift guide frame"
        verbose_name_plural = "Deposit gift guide frames"

    def __str__(self) -> str:
        label = self.media.title if self.media_id else ""
        return label or f"Frame {self.sort_order + 1}"


class ShopAnnouncementFrame(models.Model):
    """Ordered carousel slide for the mobile shop announcement strip (AppConfig singleton)."""

    app_config = models.ForeignKey(
        AppConfigSingleton,
        on_delete=models.CASCADE,
        related_name="shop_announcement_frames",
    )
    media = models.ForeignKey(
        MediaAsset,
        on_delete=models.PROTECT,
        related_name="shop_announcement_frames",
    )
    same_image_all_locales = models.BooleanField(
        default=True,
        help_text="One creative for all app languages; when off, upload per locale below.",
    )
    same_image_all_themes = models.BooleanField(
        default=True,
        help_text="One creative for light and dark theme; when off, upload light and dark variants.",
    )
    href = models.CharField(
        max_length=512,
        help_text="https://… for external links, or in-app path like /shop or /tasks.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive slides stay in the list and are hidden in the shop.",
    )
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "pk"]
        verbose_name = "Shop announcement slide"
        verbose_name_plural = "Shop announcement slides"

    def __str__(self) -> str:
        return (self.href or "")[:80] or f"Slide {self.sort_order + 1}"


class ShopAnnouncementMediaVariant(models.Model):
    """Locale/theme creative when frame toggles are off."""

    frame = models.ForeignKey(
        ShopAnnouncementFrame,
        on_delete=models.CASCADE,
        related_name="media_variants",
    )
    locale = models.CharField(
        max_length=5,
        choices=(
            ("all", "All languages"),
            ("en", "English"),
            ("ru", "Русский"),
            ("uz", "O‘zbekcha"),
        ),
    )
    appearance = models.CharField(
        max_length=8,
        choices=(
            ("any", "Light and dark"),
            ("light", "Light"),
            ("dark", "Dark"),
        ),
    )
    media = models.ForeignKey(
        MediaAsset,
        on_delete=models.PROTECT,
        related_name="shop_announcement_media_variants",
    )

    class Meta:
        unique_together = (("frame", "locale", "appearance"),)
        verbose_name = "Shop announcement media variant"
        verbose_name_plural = "Shop announcement media variants"

    def __str__(self) -> str:
        return f"{self.frame_id}:{self.locale}:{self.appearance}"


class Account(models.Model):
    """Telethon session(s): HUMO payment monitor, gift ops, and NFT parse pool.

    API id/hash are shared — set once on the first account; additional phones reuse them.
    Cap allows 1 monitor + 1 gift-ops + up to 10 NFT parse workers.
    """

    MAX_ACCOUNTS = 12
    MAX_NFT_PARSE_ACCOUNTS = 10

    # Recoverable secrets — Fernet encrypt (must send plaintext to Telethon). Never hash.
    phone_encrypted = models.TextField(blank=True, default="")
    api_id_encrypted = models.TextField(blank=True, default="")
    api_hash_encrypted = models.TextField(blank=True, default="")
    session_path = models.CharField(max_length=512, blank=True, default="", editable=False)
    is_authorized = models.BooleanField(default=False, editable=False)
    # When False, humo_monitor container idles (compose keeps it up with --wait).
    monitor_enabled = models.BooleanField(
        default=False,
        help_text="Start HUMO payment listener (Telethon). Turn on after Auth.",
    )
    ops_payment = models.BooleanField(
        default=False,
        help_text="Console payment-monitor account. Stays set when the listener is stopped.",
    )
    gift_ops = models.BooleanField(
        default=False,
        help_text="Use this session for Telegram gift catalog sync and gift sends.",
    )
    nft_parse = models.BooleanField(
        default=False,
        help_text="Use this session in the NFT resale catalog parse pool (Celery background).",
    )
    nft_custody = models.BooleanField(
        default=False,
        help_text=(
            "Dedicated custody session that holds user-deposited collectible NFTs "
            "(ignored when App Config reuses gift-ops for custody)."
        ),
    )
    telegram_username = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Filled from Telethon get_me after Auth (Fragment Stars top-up target).",
    )
    telegram_user_id = models.BigIntegerField(null=True, blank=True, default=None)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Account"
        verbose_name_plural = "Accounts"
        ordering = ["id"]

    @property
    def phone(self) -> str:
        return decrypt_text(self.phone_encrypted) if self.phone_encrypted else ""

    @phone.setter
    def phone(self, value: str) -> None:
        cleaned = (value or "").strip()
        self.phone_encrypted = encrypt_text(cleaned) if cleaned else ""

    @property
    def api_id(self) -> str:
        return decrypt_text(self.api_id_encrypted) if self.api_id_encrypted else ""

    @api_id.setter
    def api_id(self, value: str) -> None:
        cleaned = (value or "").strip()
        self.api_id_encrypted = encrypt_text(cleaned) if cleaned else ""

    @property
    def api_hash(self) -> str:
        return decrypt_text(self.api_hash_encrypted) if self.api_hash_encrypted else ""

    def set_api_hash(self, value: str) -> None:
        cleaned = (value or "").strip()
        self.api_hash_encrypted = encrypt_text(cleaned) if cleaned else ""

    def has_credentials(self) -> bool:
        api_id, api_hash = shared_telethon_api_credentials()
        return bool(self.phone and api_id and api_hash)

    def resolved_api_id(self) -> str:
        if self.api_id:
            return self.api_id
        api_id, _ = shared_telethon_api_credentials()
        return api_id

    def resolved_api_hash(self) -> str:
        if self.api_hash:
            return self.api_hash
        _, api_hash = shared_telethon_api_credentials()
        return api_hash

    def resolved_session_path(self) -> str:
        from .telethon_auth import session_path_for_phone

        phone = self.phone
        if phone:
            return session_path_for_phone(phone)
        return (self.session_path or "").strip()

    def clean(self):
        from django.core.exceptions import ValidationError

        qs = Account.objects.all()
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.count() >= self.MAX_ACCOUNTS:
            raise ValidationError(
                f"At most {self.MAX_ACCOUNTS} Telethon accounts are allowed."
            )
        if self.nft_parse:
            parse_qs = Account.objects.filter(nft_parse=True)
            if self.pk:
                parse_qs = parse_qs.exclude(pk=self.pk)
            if parse_qs.count() >= self.MAX_NFT_PARSE_ACCOUNTS:
                raise ValidationError(
                    f"At most {self.MAX_NFT_PARSE_ACCOUNTS} NFT parse accounts are allowed."
                )
        if self.monitor_enabled:
            mon = Account.objects.filter(monitor_enabled=True)
            if self.pk:
                mon = mon.exclude(pk=self.pk)
            if mon.exists():
                raise ValidationError("Only one payment monitor account is allowed.")
        if self.gift_ops:
            gifts = Account.objects.filter(gift_ops=True)
            if self.pk:
                gifts = gifts.exclude(pk=self.pk)
            if gifts.exists():
                raise ValidationError("Only one dedicated gift-ops account is allowed.")
        if self.nft_custody:
            custody = Account.objects.filter(nft_custody=True)
            if self.pk:
                custody = custody.exclude(pk=self.pk)
            if custody.exists():
                raise ValidationError("Only one dedicated NFT custody account is allowed.")

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        from .telethon_auth import session_path_for_phone

        qs = Account.objects.all()
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if not self.pk and qs.count() >= self.MAX_ACCOUNTS:
            raise ValidationError(
                f"At most {self.MAX_ACCOUNTS} Telethon accounts are allowed."
            )
        # Inherit shared API credentials when this row has none.
        if not self.api_id or not self.api_hash:
            shared_id, shared_hash = shared_telethon_api_credentials(exclude_pk=self.pk)
            if not self.api_id and shared_id:
                self.api_id = shared_id
            if not self.api_hash and shared_hash:
                self.set_api_hash(shared_hash)
        phone = self.phone
        if phone:
            self.session_path = session_path_for_phone(phone)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        from .masking import mask_phone

        bits = [mask_phone(self.phone) or "Telethon"]
        roles = []
        if self.monitor_enabled:
            roles.append("HUMO")
        if self.gift_ops:
            roles.append("Gifts")
        if self.nft_custody:
            roles.append("NFT custody")
        if self.nft_parse:
            roles.append("NFT parse")
        if roles:
            bits.append("+".join(roles))
        return " · ".join(bits)


def shared_telethon_api_credentials(*, exclude_pk: int | None = None) -> tuple[str, str]:
    """Return the first stored api_id/api_hash pair (set once across accounts)."""
    qs = Account.objects.exclude(api_id_encrypted="").exclude(api_hash_encrypted="")
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    row = qs.order_by("id").first()
    if not row:
        return "", ""
    return (row.api_id or "").strip(), (row.api_hash or "").strip()


class TelegramGift(models.Model):
    """Catalog row for ordinary unlimited Telegram star gifts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gift_id = models.CharField(max_length=64, unique=True, db_index=True)
    star_count = models.PositiveIntegerField(default=0)
    is_animated = models.BooleanField(default=False)
    title_en = models.CharField(max_length=128, blank=True, default="")
    title_ru = models.CharField(max_length=128, blank=True, default="")
    title_uz = models.CharField(max_length=128, blank=True, default="")
    is_available = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Shown in the Mini App only when True and all titles are filled.",
    )
    telegram_present = models.BooleanField(
        default=True,
        help_text="False when the last catalog sync no longer returned this gift.",
    )
    media_revision = models.ForeignKey(
        "GiftMediaRevision",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    # Telethon Document location for on-demand Telegram CDN/MTProto proxy (no local files).
    sticker_ref = models.JSONField(default=dict, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "star_count", "gift_id"]
        verbose_name = "Telegram gift"
        verbose_name_plural = "Telegram gifts"

    def titles_complete(self) -> bool:
        return bool(
            (self.title_en or "").strip()
            and (self.title_ru or "").strip()
            and (self.title_uz or "").strip()
        )

    def resolve_title(self, locale: str = "en") -> str:
        loc = (locale or "en").lower()[:2]
        mapping = {
            "en": self.title_en,
            "ru": self.title_ru,
            "uz": self.title_uz,
        }
        primary = (mapping.get(loc) or "").strip()
        if primary:
            return primary
        for key in ("en", "ru", "uz"):
            val = (mapping.get(key) or "").strip()
            if val:
                return val
        return self.gift_id

    def save(self, *args, **kwargs):
        if not self.titles_complete() or not self.telegram_present:
            self.is_available = False
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.resolve_title("en") or self.gift_id


class SpendGiftTier(models.Model):
    """Daily spend→gift reward tier configured in admin."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    telegram_gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.PROTECT,
        related_name="spend_gift_tiers",
    )
    threshold_usd = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        help_text=(
            "Required today spend in USD (sum amount_usdt_charged). "
            "Admin may enter UZS; both sides sync via FX like fixed Stars prices."
        ),
    )
    threshold_uzs = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0"),
        help_text="UZS display/entry mirror of threshold_usd (synced via FX; USD is canonical for unlock).",
    )
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    is_enabled = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name="Active",
        help_text=(
            "When off, hidden from Mini App. "
            "If the linked gift is unavailable, the tier is also hidden even when Active."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["threshold_usd", "sort_order", "pk"]
        verbose_name = "Spend gift tier"
        verbose_name_plural = "Spend gift tiers"

    def __str__(self) -> str:
        gift = self.telegram_gift.resolve_title("en") if self.telegram_gift_id else "?"
        return f"{gift} @ ${self.threshold_usd}"


class SpendGiftClaim(models.Model):
    """Operation ledger for claiming a daily spend gift (not a BuyOrder)."""

    STATUS_PENDING = "pending"
    STATUS_SUBMITTING = "submitting"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_SUBMITTING, _("Submitting")),
        (STATUS_COMPLETED, _("Completed")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_CANCELLED, _("Cancelled")),
    ]
    # Holds the daily claim slot (home shows "Получено").
    ACTIVE_STATUSES = (STATUS_PENDING, STATUS_SUBMITTING, STATUS_COMPLETED)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Public sequential number for users/admin search; UUID stays the PK / API path id.
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="spend_gift_claims",
    )
    tier = models.ForeignKey(
        SpendGiftTier,
        on_delete=models.PROTECT,
        related_name="claims",
    )
    telegram_gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.PROTECT,
        related_name="spend_gift_claims",
    )
    claim_date = models.DateField(db_index=True)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    recipient = models.CharField(max_length=64, blank=True, default="")
    recipient_telegram_id = models.BigIntegerField(default=0)
    anonymous = models.BooleanField(default=False)
    message = models.CharField(max_length=200, blank=True, default="")
    spent_usd_at_claim = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
    )
    threshold_usd = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
    )
    failure_code = models.CharField(max_length=64, blank=True, default="")
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    provider_ref = models.CharField(max_length=128, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Spend gift claim"
        verbose_name_plural = "Spend gift claims"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "tier", "claim_date"],
                condition=models.Q(
                    status__in=["pending", "submitting", "completed"]
                ),
                name="core_spendgiftclaim_active_day",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "claim_date"], name="spend_gift_claim_user_day"),
        ]

    def __str__(self) -> str:
        return f"SpendGiftClaim №{self.number} · {self.status}"


class GiftMediaRevision(models.Model):
    """Immutable media snapshot for a gift; orders point at a revision id."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.CASCADE,
        related_name="media_revisions",
    )
    preview = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    thumb = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    animated = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    telegram_file_unique_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Gift media revision"
        verbose_name_plural = "Gift media revisions"

    def __str__(self) -> str:
        return f"{self.gift_id}:{self.telegram_file_unique_id or self.id}"


class NftGiftCollection(models.Model):
    """Normalized collectible collection (base Telegram gift id)."""

    base_gift_id = models.BigIntegerField(unique=True, db_index=True)
    name = models.CharField(max_length=256, blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "base_gift_id"]
        verbose_name = "NFT gift collection"
        verbose_name_plural = "NFT gift collections"

    def __str__(self) -> str:
        return self.name or str(self.base_gift_id)


class NftGiftModel(models.Model):
    name = models.CharField(max_length=128, unique=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "NFT gift model"
        verbose_name_plural = "NFT gift models"

    def __str__(self) -> str:
        return self.name


class NftGiftBackdrop(models.Model):
    name = models.CharField(max_length=128, unique=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "NFT gift backdrop"
        verbose_name_plural = "NFT gift backdrops"

    def __str__(self) -> str:
        return self.name


class NftGiftSymbol(models.Model):
    name = models.CharField(max_length=128, unique=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "NFT gift symbol"
        verbose_name_plural = "NFT gift symbols"

    def __str__(self) -> str:
        return self.name


class CollectibleGiftListing(models.Model):
    """On-sale Telegram Collectible Gift (resale) catalog row."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.CharField(max_length=128, unique=True, db_index=True)
    base_gift_id = models.BigIntegerField(db_index=True, default=0)
    num = models.PositiveIntegerField(default=0)
    title = models.CharField(max_length=256, blank=True, default="")
    collection_name = models.CharField(max_length=256, blank=True, default="")
    stars_price = models.PositiveIntegerField(default=0)
    model = models.CharField(max_length=128, blank=True, default="")
    backdrop = models.CharField(max_length=128, blank=True, default="")
    symbol = models.CharField(max_length=128, blank=True, default="")
    collection_ref = models.ForeignKey(
        NftGiftCollection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="listings",
    )
    model_ref = models.ForeignKey(
        NftGiftModel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="listings",
    )
    backdrop_ref = models.ForeignKey(
        NftGiftBackdrop,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="listings",
    )
    symbol_ref = models.ForeignKey(
        NftGiftSymbol,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="listings",
    )
    attributes_json = models.JSONField(default=dict, blank=True)
    telegram_url = models.URLField(blank=True, default="")
    is_listed = models.BooleanField(default=True, db_index=True)
    first_seen_at = models.DateTimeField(null=True, blank=True, db_index=True)
    delisted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    purge_after = models.DateTimeField(null=True, blank=True, db_index=True)
    media_revision = models.ForeignKey(
        "CollectibleMediaRevision",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["stars_price", "slug"]
        verbose_name = "Collectible gift listing"
        verbose_name_plural = "Collectible gift listings"
        indexes = [
            models.Index(fields=["is_listed", "stars_price"]),
            models.Index(fields=["is_listed", "num"]),
            models.Index(fields=["is_listed", "first_seen_at"]),
            models.Index(fields=["is_listed", "base_gift_id", "stars_price"]),
            models.Index(fields=["is_listed", "model"]),
            models.Index(fields=["is_listed", "backdrop"]),
            models.Index(fields=["is_listed", "symbol"]),
            models.Index(fields=["is_listed", "collection_name"]),
        ]

    def display_name(self) -> str:
        title = (self.title or "").strip() or (self.collection_name or "").strip() or self.slug
        if self.num:
            return f"{title} #{self.num}"
        return title

    def __str__(self) -> str:
        return self.display_name()


class CollectibleMediaRevision(models.Model):
    """Immutable media snapshot for a collectible listing."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(
        CollectibleGiftListing,
        on_delete=models.CASCADE,
        related_name="media_revisions",
    )
    preview = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    thumb = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    animated = models.ForeignKey(
        MediaAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    telegram_file_unique_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Collectible media revision"
        verbose_name_plural = "Collectible media revisions"

    def __str__(self) -> str:
        return f"{self.listing_id}:{self.telegram_file_unique_id or self.id}"


class NftAsset(models.Model):
    """Canonical Telegram collectible identity (unique slug). Custody marketplace."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.CharField(max_length=128, unique=True, db_index=True)
    base_gift_id = models.BigIntegerField(db_index=True, default=0)
    num = models.PositiveIntegerField(default=0)
    title = models.CharField(max_length=256, blank=True, default="")
    collection_name = models.CharField(max_length=256, blank=True, default="")
    model = models.CharField(max_length=128, blank=True, default="")
    backdrop = models.CharField(max_length=128, blank=True, default="")
    symbol = models.CharField(max_length=128, blank=True, default="")
    collection_ref = models.ForeignKey(
        NftGiftCollection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_assets",
    )
    model_ref = models.ForeignKey(
        NftGiftModel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_assets",
    )
    backdrop_ref = models.ForeignKey(
        NftGiftBackdrop,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_assets",
    )
    symbol_ref = models.ForeignKey(
        NftGiftSymbol,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_assets",
    )
    attributes_json = models.JSONField(default=dict, blank=True)
    telegram_url = models.URLField(blank=True, default="")
    # Optional link to catalog listing media when available.
    catalog_listing = models.ForeignKey(
        CollectibleGiftListing,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    media_revision = models.ForeignKey(
        CollectibleMediaRevision,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    custody_msg_id = models.BigIntegerField(null=True, blank=True, default=None)
    raw_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]
        verbose_name = "NFT asset"
        verbose_name_plural = "NFT assets"

    def display_name(self) -> str:
        title = (self.title or "").strip() or (self.collection_name or "").strip() or self.slug
        if self.num:
            return f"{title} #{self.num}"
        return title

    def __str__(self) -> str:
        return self.display_name()


class UserNft(models.Model):
    """Single live ownership row per collectible slug (custody marketplace)."""

    STATUS_PENDING_CLAIM = "pending_claim"
    STATUS_IN_INVENTORY = "in_inventory"
    STATUS_LISTED = "listed"
    STATUS_RESERVED = "reserved"
    STATUS_WITHDRAWING = "withdrawing"
    STATUS_WITHDRAWN = "withdrawn"
    STATUS_MISSING = "missing"
    STATUS_CHOICES = (
        (STATUS_PENDING_CLAIM, "Pending claim"),
        (STATUS_IN_INVENTORY, "In inventory"),
        (STATUS_LISTED, "Listed"),
        (STATUS_RESERVED, "Reserved"),
        (STATUS_WITHDRAWING, "Withdrawing"),
        (STATUS_WITHDRAWN, "Withdrawn"),
        (STATUS_MISSING, "Missing from custody"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.OneToOneField(
        NftAsset,
        on_delete=models.CASCADE,
        related_name="ownership",
    )
    owner = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_nfts",
    )
    status = models.CharField(
        max_length=24,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING_CLAIM,
        db_index=True,
    )
    # Seller asking price in Stars when listed (marketplace).
    list_price_stars = models.PositiveIntegerField(default=0)
    # Snapshot before reserve so cancel can restore listed vs inventory.
    pre_reserve_status = models.CharField(max_length=24, blank=True, default="")
    reserved_order = models.ForeignKey(
        "BuyOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reserved_nfts",
    )
    deposited_from_telegram_id = models.BigIntegerField(db_index=True, null=True, blank=True)
    deposited_at = models.DateTimeField(null=True, blank=True)
    listed_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    is_frozen = models.BooleanField(
        default=False,
        help_text="When True, owner cannot list/withdraw; hidden from marketplace.",
    )
    admin_note = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "User NFT"
        verbose_name_plural = "User NFTs"
        indexes = [
            models.Index(fields=["status", "list_price_stars"]),
            models.Index(fields=["owner", "status"]),
            models.Index(fields=["deposited_from_telegram_id", "status"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["reserved_order"],
                condition=models.Q(reserved_order__isnull=False),
                name="usernft_unique_reserved_order",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.asset.slug} · {self.status}"


class UserNftEvent(models.Model):
    """Per-user NFT inventory history (list/unlist/sold/bought/withdraw/…)."""

    KIND_DEPOSITED = "deposited"
    KIND_CLAIMED = "claimed"
    KIND_LISTED = "listed"
    KIND_UNLISTED = "unlisted"
    KIND_PRICE_CHANGED = "price_changed"
    KIND_SOLD = "sold"
    KIND_BOUGHT = "bought"
    KIND_WITHDRAWN = "withdrawn"
    KIND_MISSING = "missing"
    KIND_ADMIN_TRANSFER = "admin_transfer"
    KIND_ADMIN_ASSIGN = "admin_assign"
    KIND_ADMIN_SEIZE = "admin_seize"
    KIND_ADMIN_RESTORE = "admin_restore"
    KIND_ADMIN_FREEZE = "admin_freeze"
    KIND_ADMIN_UNFREEZE = "admin_unfreeze"
    KIND_ADMIN_FORCE_LIST = "admin_force_list"
    KIND_ADMIN_RELEASE = "admin_release"
    KIND_CHOICES = (
        (KIND_DEPOSITED, "Deposited"),
        (KIND_CLAIMED, "Claimed"),
        (KIND_LISTED, "Listed"),
        (KIND_UNLISTED, "Unlisted"),
        (KIND_PRICE_CHANGED, "Price changed"),
        (KIND_SOLD, "Sold"),
        (KIND_BOUGHT, "Bought"),
        (KIND_WITHDRAWN, "Withdrawn"),
        (KIND_MISSING, "Missing"),
        (KIND_ADMIN_TRANSFER, "Admin transfer"),
        (KIND_ADMIN_ASSIGN, "Admin assign"),
        (KIND_ADMIN_SEIZE, "Admin seize"),
        (KIND_ADMIN_RESTORE, "Admin restore"),
        (KIND_ADMIN_FREEZE, "Admin freeze"),
        (KIND_ADMIN_UNFREEZE, "Admin unfreeze"),
        (KIND_ADMIN_FORCE_LIST, "Admin force list"),
        (KIND_ADMIN_RELEASE, "Admin release"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Public sequential number (global across gift / premium / NFT events); UUID stays the PK.
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="nft_events")
    asset = models.ForeignKey(
        NftAsset,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    slug = models.CharField(max_length=128, db_index=True)
    kind = models.CharField(max_length=24, choices=KIND_CHOICES, db_index=True)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "User NFT event"
        verbose_name_plural = "User NFT events"
        indexes = [
            models.Index(fields=["user", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.slug} · {self.kind}"


class Wallet(models.Model):
    """Singleton Fragment treasury wallet (TON seed + session cookies).

    Live fulfillment buys Stars via fragment-api-py using USDT on TON.
    ``swap_execution_enabled`` remains the live-execution kill-switch.
    """

    address = models.CharField(max_length=128, blank=True, default="")
    # FragmentAPI wallet_version: V5R1 / V4R2 (admin may store W5).
    wallet_version = models.CharField(max_length=16, blank=True, default="V5R1")
    mnemonic_encrypted = models.TextField(blank=True, default="")
    fragment_cookies_encrypted = models.TextField(blank=True, default="")
    fragment_phone = models.CharField(max_length=32, blank=True, default="")
    fragment_authenticated_at = models.DateTimeField(null=True, blank=True)
    # Kill-switch: off blocks live Fragment purchases.
    swap_execution_enabled = models.BooleanField(default=True)

    # Binance → Fragment USDT (TON network) auto top-up. Main funds stay on Binance.
    binance_topup_enabled = models.BooleanField(default=False)
    binance_usdt_min_threshold = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("5"),
        help_text="Trigger a Binance USDT (TON) withdraw when Fragment wallet USDT is below this.",
    )
    binance_usdt_topup_amount = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("10"),
        help_text=(
            "USDT that must arrive on the Fragment TON wallet per top-up. "
            "Withdraw fee is added on Binance. Floor is Binance USDT/TON withdrawMin."
        ),
    )
    binance_topup_status = models.CharField(max_length=240, blank=True, default="")
    binance_last_withdraw_id = models.CharField(max_length=64, blank=True, default="")
    binance_pending_withdraw_id = models.CharField(max_length=64, blank=True, default="")
    binance_pending_amount = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("0"),
    )
    binance_last_topup_at = models.DateTimeField(null=True, blank=True)
    binance_awaiting_credit_until = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Wallet"
        verbose_name_plural = "Wallet"

    @property
    def mnemonic(self) -> str:
        return decrypt_text(self.mnemonic_encrypted) if self.mnemonic_encrypted else ""

    def set_mnemonic(self, value: str) -> None:
        self.mnemonic_encrypted = encrypt_text(value) if value else ""

    @property
    def fragment_cookies(self) -> dict:
        import json

        raw = decrypt_text(self.fragment_cookies_encrypted) if self.fragment_cookies_encrypted else ""
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def set_fragment_cookies(self, cookies: dict | None) -> None:
        import json

        if not cookies:
            self.fragment_cookies_encrypted = ""
            return
        payload = json.dumps(cookies, separators=(",", ":"), sort_keys=True)
        self.fragment_cookies_encrypted = encrypt_text(payload)

    def is_live(self) -> bool:
        return bool(self.mnemonic)

    def can_execute_swaps(self) -> bool:
        return self.is_live() and bool(self.swap_execution_enabled)

    def clean(self):
        from django.core.exceptions import ValidationError

        qs = Wallet.objects.all()
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError("Only one wallet is allowed. Edit the existing wallet.")

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        if not self.pk and Wallet.objects.exists():
            raise ValidationError("Only one wallet is allowed. Edit the existing wallet.")
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        from .masking import mask_ton_address

        return mask_ton_address(self.address) or "Treasury wallet"


class Asset(models.Model):
    """Buyable catalog entries. MVP: STARS. metadata.product_type enables future Premium/NFT/etc."""

    symbol = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64)
    chain = models.CharField(max_length=32, default="telegram")
    decimals = models.PositiveSmallIntegerField(default=0)
    contract_address = models.CharField(max_length=128, blank=True, default="")
    icon_url = models.URLField(blank=True, default="")
    is_enabled = models.BooleanField(default=True, db_index=True)
    is_native = models.BooleanField(default=False)
    min_buy_amount = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("50"))
    max_buy_amount = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("3000"))
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["symbol"]

    def __str__(self) -> str:
        return self.symbol

    @property
    def product_type(self) -> str:
        meta = self.metadata if isinstance(self.metadata, dict) else {}
        return str(meta.get("product_type") or self.symbol.lower())


class StarsPackage(models.Model):
    """Admin-configured Stars package chips shown on the home buy form."""

    quantity = models.PositiveIntegerField(unique=True)
    sort_order = models.PositiveSmallIntegerField(default=0, db_index=True)
    is_enabled = models.BooleanField(default=True, db_index=True)
    is_default = models.BooleanField(
        default=False,
        help_text="Exactly one enabled package should be default (auto-selected on home).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "quantity"]
        verbose_name = "Stars package"
        verbose_name_plural = "Stars packages"

    def __str__(self) -> str:
        return f"{self.quantity} Stars"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default and self.is_enabled:
            StarsPackage.objects.exclude(pk=self.pk).filter(is_default=True).update(is_default=False)


class WalletLedgerEntry(models.Model):
    """Append-only multi-asset ledger (future user wallet + admin adjust)."""

    CREDIT = "credit"
    DEBIT = "debit"
    ENTRY_TYPE_CHOICES = [(CREDIT, _("Credit")), (DEBIT, _("Debit"))]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ledger_entries")
    entry_type = models.CharField(max_length=8, choices=ENTRY_TYPE_CHOICES)
    asset_symbol = models.CharField(max_length=16, default="USDT", db_index=True)
    amount = models.DecimalField(max_digits=28, decimal_places=18)
    reason = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=128, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "asset_symbol", "created_at"], name="ledger_user_asset_idx"),
        ]


class TreasuryLedgerEntry(models.Model):
    """Platform USDT treasury journal — credits (top-ups) and debits (JIT swaps)."""

    CREDIT = "credit"
    DEBIT = "debit"
    ENTRY_TYPE_CHOICES = [(CREDIT, _("Credit")), (DEBIT, _("Debit"))]

    entry_type = models.CharField(max_length=8, choices=ENTRY_TYPE_CHOICES)
    asset_symbol = models.CharField(max_length=16, default="USDT", db_index=True)
    amount = models.DecimalField(max_digits=28, decimal_places=18)
    reason = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=128, unique=True)
    order = models.ForeignKey(
        "BuyOrder",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="treasury_entries",
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Denormalized running balance after this entry (USDT).
    balance_after = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("0"))

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Treasury ledger entry"
        verbose_name_plural = "Treasury ledger"


class BuyOrder(models.Model):
    """Fiat → digital-goods order. MVP: Telegram Stars via Fragment (USDT on TON)."""

    STATUS_QUOTE = "quote"
    STATUS_PENDING_PAYMENT = "pending_payment"
    STATUS_PAID = "paid"
    STATUS_FULFILLING = "fulfilling"
    # Legacy aliases kept so old rows / clients never explode mid-deploy.
    STATUS_SWAPPING = "swapping"
    STATUS_SENDING = "sending"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_FROZEN = "frozen"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_QUOTE, _("Quote")),
        (STATUS_PENDING_PAYMENT, _("Pending payment")),
        (STATUS_PAID, _("Paid")),
        (STATUS_FULFILLING, _("Fulfilling")),
        (STATUS_SWAPPING, _("Swapping")),
        (STATUS_SENDING, _("Sending")),
        (STATUS_COMPLETED, _("Completed")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_FROZEN, _("Frozen")),
        (STATUS_CANCELLED, _("Cancelled")),
        (STATUS_EXPIRED, _("Expired")),
    ]
    ACTIVE_FULFILL_STATUSES = (STATUS_PAID, STATUS_FULFILLING, STATUS_SWAPPING, STATUS_SENDING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Public sequential number for users/admin search; UUID stays the PK / API path id.
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="buy_orders")
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name="buy_orders")
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING_PAYMENT, db_index=True)

    # What user receives (Stars quantity stored in amount_crypto for schema continuity).
    amount_crypto = models.DecimalField(max_digits=28, decimal_places=18)
    # Telegram username without leading @.
    recipient = models.CharField(max_length=64, blank=True, default="")
    # Legacy column — mirrored from recipient until dropped in a later cleanup.
    destination_address = models.CharField(max_length=128, blank=True, default="")

    # What user pays
    fiat_currency = models.CharField(max_length=3, default="UZS")
    amount_fiat = models.DecimalField(max_digits=18, decimal_places=2)
    amount_usdt_cost = models.DecimalField(
        max_digits=28,
        decimal_places=18,
        help_text="USDT cost on Fragment (pre-margin) for this Stars quantity.",
    )
    amount_usdt_charged = models.DecimalField(
        max_digits=28,
        decimal_places=18,
        help_text="USDT equivalent charged to user after buy margin.",
    )
    margin_percent = models.PositiveSmallIntegerField(default=3)

    subscription_discount_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0")
    )
    subscription_plan = models.ForeignKey(
        "SubscriptionPlan",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="buy_orders",
    )
    amount_fiat_before_discount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Fiat before subscription discount (null = no discount applied).",
    )

    # Provider quote snapshot (Fragment). Legacy stonfi_* columns kept empty.
    stonfi_offer_units = models.CharField(max_length=64, blank=True, default="")
    stonfi_ask_units = models.CharField(max_length=64, blank=True, default="")
    stonfi_min_ask_units = models.CharField(max_length=64, blank=True, default="")
    stonfi_router_address = models.CharField(max_length=128, blank=True, default="")
    stonfi_pool_address = models.CharField(max_length=128, blank=True, default="")
    stonfi_raw = models.JSONField(default=dict, blank=True)

    quote_expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    # Machine code for client i18n (e.g. INSUFFICIENT_TREASURY).
    failure_code = models.CharField(max_length=64, blank=True, default="")

    frozen_at = models.DateTimeField(null=True, blank=True)
    freeze_reason = models.CharField(max_length=255, blank=True, default="")
    freeze_code = models.CharField(max_length=64, blank=True, default="")
    freeze_source = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="risk_engine | system | admin",
    )
    manual_fulfill_only = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "When True: block ALL system fulfill (payment auto-queue, treasury retry, "
            "stale requeue, admin Process, Unfreeze+Process). "
            "Admin sends Stars outside the app, then Mark as complete only."
        ),
    )

    swap_tx_hash = models.CharField(max_length=128, blank=True, default="")
    payout_tx_hash = models.CharField(max_length=128, blank=True, default="")
    dry_run = models.BooleanField(default=True)

    idempotency_key = models.CharField(max_length=128, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    # Empty = main StarPay.
    assigned_partner = models.ForeignKey(
        "Partner",
        verbose_name=_("Assigned partner"),
        null=True,
        blank=True,
        # Deleting a partner must not silently hand their orders to StarPay.
        on_delete=models.PROTECT,
        related_name="orders",
    )
    # Who executed the order; survives handoff and partner deletion.
    provider_snapshot = models.JSONField(default=dict, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    TERMINAL_STATUSES = ("completed", "cancelled", "expired")

    def snapshot_provider(self, *, final: bool = False) -> bool:
        """Record the current partner. A final snapshot is never overwritten."""
        if not self.assigned_partner_id or (self.provider_snapshot or {}).get("final"):
            return False
        from . import partner_signer

        partner = self.assigned_partner
        signer = partner_signer.current()
        wallet = None if signer and signer.address else partner.wallets.first()
        self.provider_snapshot = {
            "partner_id": partner.pk,
            "external_id": partner.external_id,
            "name": partner.name or partner.username or partner.external_id,
            "wallet": signer.address if signer and signer.address else (wallet.address if wallet else ""),
            "captured_at": django_timezone.now().isoformat(),
            "final": final,
        }
        return True

    def save(self, *args, **kwargs):
        if self.status in self.TERMINAL_STATUSES and self.snapshot_provider(final=True):
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "provider_snapshot"}
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "created_at"], name="buyorder_user_status_idx"),
        ]

    @property
    def quantity(self) -> int:
        return int(Decimal(self.amount_crypto))

    def __str__(self) -> str:
        return f"№{self.number} · {self.quantity} {self.asset.symbol} → @{self.recipient or self.destination_address} ({self.status})"


class PaymentCard(models.Model):
    """Single receiving bank card for exact-amount HUMO/Uzcard transfers."""

    BRAND_HUMO = "humo"
    BRAND_UZCARD = "uzcard"
    BRAND_CHOICES = (
        (BRAND_HUMO, "HUMO"),
        (BRAND_UZCARD, "Uzcard"),
    )

    # Full PAN must be shown to the payer → encrypt at rest. Match scrapes via last4 (plain).
    number_encrypted = models.TextField(blank=True, default="")
    first_name = models.CharField(max_length=64, blank=True, default="")
    last_name = models.CharField(max_length=64, blank=True, default="")
    last4 = models.CharField(max_length=4, editable=False, db_index=True)
    brand = models.CharField(
        max_length=16,
        choices=BRAND_CHOICES,
        default=BRAND_HUMO,
        help_text="Which bank bot the payment monitor listens to. Does not change Telethon auth.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "Payment card"
        verbose_name_plural = "Payment card"

    @property
    def number(self) -> str:
        return decrypt_text(self.number_encrypted) if self.number_encrypted else ""

    @number.setter
    def number(self, value: str) -> None:
        cleaned = (value or "").strip()
        self.number_encrypted = encrypt_text(cleaned) if cleaned else ""

    @property
    def holder_name(self) -> str:
        return f"{(self.first_name or '').strip()} {(self.last_name or '').strip()}".strip()

    def clean(self):
        from django.core.exceptions import ValidationError

        qs = PaymentCard.objects.all()
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError(_("Only one payment card is allowed. Edit the existing card."))

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        digits = "".join(ch for ch in (self.number or "") if ch.isdigit())
        self.last4 = digits[-4:] if len(digits) >= 4 else digits
        if not self.pk and PaymentCard.objects.exists():
            raise ValidationError(_("Only one payment card is allowed. Edit the existing card."))
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        from .masking import mask_card_number

        if self.last4:
            return f"•••• {self.last4}"
        return mask_card_number(self.number) or "Payment card"


class Payment(models.Model):
    """Fiat payment against a buy order, subscription order, or crypto operation."""

    PROVIDER_MOCK = "mock"
    PROVIDER_CARD_TG = "card_tg"
    PROVIDER_INPAY_CLICK = "inpay_click"
    PROVIDER_INPAY_PAYME = "inpay_payme"
    PROVIDER_WHOP = "whop"
    PROVIDER_PRIME = "prime"
    PROVIDER_CHOICES = [
        (PROVIDER_MOCK, _("Mock")),
        (PROVIDER_CARD_TG, _("Card (Telegram scrape)")),
        (PROVIDER_INPAY_CLICK, _("Click (inPAY)")),
        (PROVIDER_INPAY_PAYME, _("Payme (inPAY)")),
        (PROVIDER_WHOP, _("Card (Whop)")),
        (PROVIDER_PRIME, _("Card / SBP (PrimePayments)")),
    ]

    STATUS_PENDING = "pending"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_SUCCEEDED, _("Succeeded")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_CANCELLED, _("Cancelled")),
        (STATUS_EXPIRED, _("Expired")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(
        BuyOrder,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    subscription_order = models.ForeignKey(
        "SubscriptionOrder",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    crypto_operation = models.ForeignKey(
        "CryptoOperation",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    # Set when a partner pays commission debt to the StarPay card.
    partner = models.ForeignKey(
        "Partner",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="settlements",
    )
    provider = models.CharField(max_length=32, choices=PROVIDER_CHOICES, default=PROVIDER_CARD_TG)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    fiat_currency = models.CharField(max_length=3)
    # Quoted fiat (before unique suffix).
    amount_fiat = models.DecimalField(max_digits=18, decimal_places=2)
    # Exact amount user must send (UZS integer = base + payment_id).
    amount_to_pay = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    payment_id = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text="UZS suffix 0–99 among open payments (0 = base amount; bumped only on clash).",
    )
    archived_payment_id = models.PositiveSmallIntegerField(null=True, blank=True)
    card = models.ForeignKey(
        PaymentCard,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payments",
    )
    # Customer payments for a partner order land on that partner's card.
    # The unique sum is per receiving card, so the main card can reuse it.
    partner_card = models.ForeignKey(
        "PartnerCard",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payments",
    )
    provider_ref = models.CharField(max_length=128, blank=True, default="")
    checkout_url = models.URLField(max_length=1024, blank=True, default="")
    idempotency_key = models.CharField(max_length=128, unique=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    succeeded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "amount_to_pay", "created_at"], name="payment_match_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["card", "amount_to_pay"],
                condition=models.Q(status="pending", provider="card_tg", fiat_currency="UZS"),
                name="payment_unique_pending_card_amount_uzs",
            ),
            models.UniqueConstraint(
                fields=["amount_to_pay"],
                condition=models.Q(
                    status="pending",
                    provider="card_tg",
                    fiat_currency="UZS",
                    card__isnull=True,
                    partner_card__isnull=True,
                ),
                name="payment_unique_pending_amount_uzs",
            ),
            models.UniqueConstraint(
                fields=["partner_card", "amount_to_pay"],
                condition=models.Q(
                    status="pending",
                    provider="card_tg",
                    fiat_currency="UZS",
                    partner_card__isnull=False,
                ),
                name="payment_unique_pending_partner_card_amount_uzs",
            ),
            models.CheckConstraint(
                check=(
                    models.Q(
                        order__isnull=False,
                        subscription_order__isnull=True,
                        crypto_operation__isnull=True,
                        partner__isnull=True,
                    )
                    | models.Q(
                        order__isnull=True,
                        subscription_order__isnull=False,
                        crypto_operation__isnull=True,
                        partner__isnull=True,
                    )
                    | models.Q(
                        order__isnull=True,
                        subscription_order__isnull=True,
                        crypto_operation__isnull=False,
                        partner__isnull=True,
                    )
                    | models.Q(
                        order__isnull=True,
                        subscription_order__isnull=True,
                        crypto_operation__isnull=True,
                        partner__isnull=False,
                    )
                ),
                name="payment_exactly_one_target",
            ),
        ]


class PaymentEvent(models.Model):
    """Audit log of scraped bank notifications and match attempts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(
        Payment,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="events",
    )
    order = models.ForeignKey(
        BuyOrder,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payment_events",
    )
    source = models.CharField(max_length=32, default="humo_bot")
    telegram_message_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    raw_text = models.TextField(blank=True, default="")
    parsed_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    parsed_card_last4 = models.CharField(max_length=4, blank=True, default="")
    matched = models.BooleanField(default=False, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "telegram_message_id"],
                condition=~models.Q(telegram_message_id=None),
                name="paymentevent_unique_tg_msg",
            ),
        ]


class OnChainTransfer(models.Model):
    """On-chain step linked to an order (swap and/or payout)."""

    KIND_SWAP = "swap"
    KIND_PAYOUT = "payout"
    KIND_CHOICES = [(KIND_SWAP, _("Swap")), (KIND_PAYOUT, _("Payout"))]

    STATUS_PENDING = "pending"
    STATUS_SUBMITTED = "submitted"
    STATUS_CONFIRMED = "confirmed"
    STATUS_FAILED = "failed"
    STATUS_DRY_RUN = "dry_run"
    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_SUBMITTED, _("Submitted")),
        (STATUS_CONFIRMED, _("Confirmed")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_DRY_RUN, _("Dry run")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(BuyOrder, on_delete=models.CASCADE, related_name="onchain_transfers")
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    asset_symbol = models.CharField(max_length=16)
    amount = models.DecimalField(max_digits=28, decimal_places=18)
    from_address = models.CharField(max_length=128, blank=True, default="")
    to_address = models.CharField(max_length=128, blank=True, default="")
    tx_hash = models.CharField(max_length=128, blank=True, default="", db_index=True)
    treasury_entry = models.ForeignKey(
        TreasuryLedgerEntry,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="onchain_transfers",
    )
    idempotency_key = models.CharField(max_length=128, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class AnalyticsEvent(models.Model):
    SOURCE_WEB = "web"
    SOURCE_SERVER = "server"
    SOURCE_BOT = "bot"
    SOURCE_CHOICES = [
        (SOURCE_WEB, _("Web")),
        (SOURCE_SERVER, _("Server")),
        (SOURCE_BOT, _("Bot")),
    ]

    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="analytics_events")
    event_type = models.CharField(max_length=64, db_index=True)
    path = models.CharField(max_length=255, blank=True, default="", db_index=True)
    session_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_WEB, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["event_type", "created_at"], name="analytics_evt_created_idx"),
            models.Index(fields=["user", "created_at"], name="analytics_user_created_idx"),
        ]


class ReferralLink(models.Model):
    owner = models.OneToOneField(User, on_delete=models.CASCADE, related_name="referral_link")
    code = models.CharField(max_length=32, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RewardBalance(models.Model):
    """Per-user reward wallet balance (STARS; asset_symbol for future assets)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reward_balances")
    asset_symbol = models.CharField(max_length=16, default="STARS", db_index=True)
    available = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("0"))
    lifetime_earned = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("0"))
    lifetime_withdrawn = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("0"))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "asset_symbol"],
                name="reward_balance_user_asset_uniq",
            )
        ]
        indexes = [
            models.Index(fields=["user", "asset_symbol"], name="reward_bal_user_asset_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.asset_symbol}={self.available}"


class CryptoOperation(models.Model):
    """Non-order ops (reward withdraw via Fragment, Stars balance top-up). Not a BuyOrder."""

    OP_REWARD_WITHDRAW = "reward_withdraw"
    OP_BALANCE_TOPUP = "balance_topup"
    OP_TYPE_CHOICES = [
        (OP_REWARD_WITHDRAW, _("Reward withdraw")),
        (OP_BALANCE_TOPUP, _("Balance top-up")),
    ]

    STATUS_PENDING = "pending"
    STATUS_SUBMITTING = "submitting"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_FROZEN = "frozen"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_SUBMITTING, _("Submitting")),
        (STATUS_COMPLETED, _("Completed")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_FROZEN, _("Frozen")),
        (STATUS_CANCELLED, _("Cancelled")),
    ]

    PROVIDER_FRAGMENT = "fragment"
    PROVIDER_CHOICES = [
        (PROVIDER_FRAGMENT, _("Fragment")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="crypto_operations")
    op_type = models.CharField(max_length=32, choices=OP_TYPE_CHOICES, db_index=True)
    status = models.CharField(
        max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True
    )
    provider = models.CharField(
        max_length=16, choices=PROVIDER_CHOICES, blank=True, default="", db_index=True
    )
    asset_symbol = models.CharField(max_length=16, default="STARS", db_index=True)
    amount = models.DecimalField(max_digits=28, decimal_places=18)
    # Telegram username without @ (Fragment recipient).
    destination_address = models.CharField(max_length=128, blank=True, default="")
    external_id = models.CharField(max_length=128, blank=True, default="")
    failure_code = models.CharField(max_length=64, blank=True, default="")
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    frozen_at = models.DateTimeField(null=True, blank=True)
    freeze_reason = models.CharField(max_length=255, blank=True, default="")
    freeze_code = models.CharField(max_length=64, blank=True, default="")
    freeze_source = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="risk_engine | system | admin",
    )
    idempotency_key = models.CharField(max_length=128, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "created_at"], name="crypto_op_user_status_idx"),
        ]

    def __str__(self) -> str:
        return f"Op №{self.number} · {self.op_type} · {self.amount} {self.asset_symbol} ({self.status})"


class UserRiskProfile(models.Model):
    """Per-user antifraud profile (score + level + component scores)."""

    LEVEL_LOW = "LOW"
    LEVEL_MEDIUM = "MEDIUM"
    LEVEL_HIGH = "HIGH"
    LEVEL_BLOCKED = "BLOCKED"
    LEVEL_CHOICES = [
        (LEVEL_LOW, _("Low")),
        (LEVEL_MEDIUM, _("Medium")),
        (LEVEL_HIGH, _("High")),
        (LEVEL_BLOCKED, _("Blocked")),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="risk_profile")
    risk_score = models.PositiveSmallIntegerField(default=0)
    risk_level = models.CharField(max_length=16, choices=LEVEL_CHOICES, default=LEVEL_LOW, db_index=True)
    velocity_score = models.PositiveSmallIntegerField(default=0)
    payment_score = models.PositiveSmallIntegerField(default=0)
    account_score = models.PositiveSmallIntegerField(default=0)
    device_score = models.PositiveSmallIntegerField(default=0)
    behavior_score = models.PositiveSmallIntegerField(default=0)
    amount_score = models.PositiveSmallIntegerField(default=0)
    manual_override_level = models.CharField(
        max_length=16,
        choices=LEVEL_CHOICES,
        blank=True,
        default="",
        help_text="When set, overrides computed risk_level.",
    )
    override_reason = models.CharField(max_length=255, blank=True, default="")
    first_seen_at = models.DateTimeField(null=True, blank=True)
    last_payment_at = models.DateTimeField(null=True, blank=True)
    last_review_at = models.DateTimeField(null=True, blank=True)

    # Soft account hold after a RISK freeze (not system/treasury errors).
    risk_hold_active = models.BooleanField(
        default=False,
        db_index=True,
        help_text="When True, subsequent money ops are force-held (user can still browse).",
    )
    risk_hold_at = models.DateTimeField(null=True, blank=True)
    risk_hold_code = models.CharField(max_length=64, blank=True, default="")
    risk_hold_reason = models.CharField(max_length=255, blank=True, default="")
    risk_hold_trigger_order = models.ForeignKey(
        "BuyOrder",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    risk_hold_trigger_op = models.ForeignKey(
        "CryptoOperation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    # Trust progression: only successful money outcomes increment this (not idle time).
    successful_money_settles = models.PositiveIntegerField(
        default=0,
        help_text="Count of successful buy/topup/withdraw/subscription/NFT settles.",
    )
    # After a RISK hold is cleared by admin, keep elevated scrutiny until settles recover.
    rehab_required = models.BooleanField(
        default=False,
        help_text="Elevated scrutiny after risk hold; cleared after successful settles.",
    )
    rehab_until_settles = models.PositiveIntegerField(
        default=0,
        help_text="Clear rehab_required once successful_money_settles reaches this value.",
    )
    # Personal ceiling adjusters (basis points, 10000 = 1.0). Neutral = no change.
    limit_bonus_bp = models.PositiveIntegerField(
        default=10000,
        help_text="Personal limit growth factor in basis points (10000=1.0). Grows on clean settles.",
    )
    limit_penalty_bp = models.PositiveIntegerField(
        default=10000,
        help_text="Personal limit shrink factor in basis points (10000=1.0). Shrinks on hard/emergency.",
    )
    last_limit_adjust_on = models.DateField(
        null=True,
        blank=True,
        help_text="Local date of last personal limit bonus/penalty adjust.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "User risk profile"
        verbose_name_plural = "User risk profiles"

    def __str__(self) -> str:
        return f"Risk {self.user_id}: {self.risk_score}/{self.risk_level}"


class RiskAssessment(models.Model):
    """Snapshot of a risk decision for a payment / order / crypto operation."""

    KIND_ORDER = "order"
    KIND_TOPUP = "topup"
    KIND_WITHDRAW = "withdraw"
    KIND_SUBSCRIPTION = "subscription"
    KIND_CHOICES = [
        (KIND_ORDER, _("Order")),
        (KIND_TOPUP, _("Top-up")),
        (KIND_WITHDRAW, _("Withdraw")),
        (KIND_SUBSCRIPTION, _("Subscription")),
    ]

    DECISION_ALLOW = "allow"
    DECISION_DELAY = "delay"
    DECISION_HOLD = "hold"
    DECISION_REJECT = "reject"
    DECISION_CHOICES = [
        (DECISION_ALLOW, _("Allow")),
        (DECISION_DELAY, _("Delay")),
        (DECISION_HOLD, _("Hold")),
        (DECISION_REJECT, _("Reject")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="risk_assessments")
    order = models.ForeignKey(
        BuyOrder, null=True, blank=True, on_delete=models.SET_NULL, related_name="risk_assessments"
    )
    payment = models.ForeignKey(
        "Payment", null=True, blank=True, on_delete=models.SET_NULL, related_name="risk_assessments"
    )
    crypto_operation = models.ForeignKey(
        CryptoOperation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="risk_assessments",
    )
    kind = models.CharField(max_length=32, choices=KIND_CHOICES, db_index=True)
    decision = models.CharField(max_length=16, choices=DECISION_CHOICES, db_index=True)
    risk_score = models.PositiveSmallIntegerField(default=0)
    risk_level = models.CharField(max_length=16, blank=True, default="")
    user_risk_score = models.PositiveSmallIntegerField(default=0)
    user_risk_level = models.CharField(max_length=16, blank=True, default="")
    factors = models.JSONField(default=list, blank=True)
    fingerprint = models.JSONField(
        default=dict,
        blank=True,
        help_text="Safe payment fingerprint (provider ref, IP, card_id) — never PAN/CVV.",
    )
    reason_codes = models.JSONField(
        default=list,
        blank=True,
        help_text="Immutable machine reason codes at decision time (e.g. LIMIT_HARD, NEW_DEVICE).",
    )
    context_snapshot = models.JSONField(
        default=dict,
        blank=True,
        help_text="Immutable layered context: device/network/payment/account/velocity/tx/relationship.",
    )
    engine_version = models.CharField(max_length=32, blank=True, default="")
    policy_version = models.CharField(max_length=64, blank=True, default="")
    limit_stage = models.CharField(max_length=16, blank=True, default="")
    arm_account_hold = models.BooleanField(default=False)
    amount_uzs = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    amount_stars = models.DecimalField(max_digits=28, decimal_places=18, null=True, blank=True)
    reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"], name="risk_assess_user_created_idx"),
            models.Index(fields=["decision", "created_at"], name="risk_assess_decision_idx"),
        ]

    def __str__(self) -> str:
        return f"RiskAssess {self.decision} score={self.risk_score} ({self.kind})"


class RiskEvent(models.Model):
    """Append-only history of freezes, holds, releases and account restrictions."""

    TYPE_ACCOUNT_HOLD_ARMED = "account_hold_armed"
    TYPE_ACCOUNT_HOLD_CLEARED = "account_hold_cleared"
    TYPE_REHAB_CLEARED = "rehab_cleared"
    TYPE_ORDER_FROZEN = "order_frozen"
    TYPE_ORDER_UNFROZEN = "order_unfrozen"
    TYPE_ORDER_APPROVED = "order_approved"
    TYPE_OP_FROZEN = "op_frozen"
    TYPE_OP_UNFROZEN = "op_unfrozen"
    TYPE_OP_APPROVED = "op_approved"
    TYPE_DECISION_HOLD = "decision_hold"
    TYPE_DECISION_REJECT = "decision_reject"
    TYPE_LIMIT_PENALTY = "limit_penalty"
    TYPE_USER_BLOCKED = "user_blocked"
    TYPE_USER_UNBLOCKED = "user_unblocked"
    TYPE_MONEY_OPS_FROZEN = "money_ops_frozen"
    TYPE_MONEY_OPS_UNFROZEN = "money_ops_unfrozen"
    TYPE_REWARD_BALANCE_FROZEN = "reward_balance_frozen"
    TYPE_REWARD_BALANCE_UNFROZEN = "reward_balance_unfrozen"
    TYPE_NFT_INVENTORY_FROZEN = "nft_inventory_frozen"
    TYPE_NFT_INVENTORY_UNFROZEN = "nft_inventory_unfrozen"
    TYPE_ATTEMPT_BLOCKED = "attempt_blocked"
    TYPE_RISK_RESET = "risk_reset"
    TYPE_CHOICES = [
        (TYPE_ACCOUNT_HOLD_ARMED, _("Account hold armed")),
        (TYPE_ACCOUNT_HOLD_CLEARED, _("Account hold cleared")),
        (TYPE_REHAB_CLEARED, _("Rehab finished")),
        (TYPE_ORDER_FROZEN, _("Order frozen")),
        (TYPE_ORDER_UNFROZEN, _("Order unfrozen")),
        (TYPE_ORDER_APPROVED, _("Order unfrozen + processed")),
        (TYPE_OP_FROZEN, _("Operation frozen")),
        (TYPE_OP_UNFROZEN, _("Operation unfrozen")),
        (TYPE_OP_APPROVED, _("Operation unfrozen + processed")),
        (TYPE_DECISION_HOLD, _("Engine decision: hold")),
        (TYPE_DECISION_REJECT, _("Engine decision: reject")),
        (TYPE_LIMIT_PENALTY, _("Personal limit penalty")),
        (TYPE_USER_BLOCKED, _("User blocked")),
        (TYPE_USER_UNBLOCKED, _("User unblocked")),
        (TYPE_MONEY_OPS_FROZEN, _("Money ops frozen")),
        (TYPE_MONEY_OPS_UNFROZEN, _("Money ops unfrozen")),
        (TYPE_REWARD_BALANCE_FROZEN, _("Reward balance frozen")),
        (TYPE_REWARD_BALANCE_UNFROZEN, _("Reward balance unfrozen")),
        (TYPE_NFT_INVENTORY_FROZEN, _("NFT inventory frozen")),
        (TYPE_NFT_INVENTORY_UNFROZEN, _("NFT inventory unfrozen")),
        (TYPE_ATTEMPT_BLOCKED, _("Blocked attempt")),
        (TYPE_RISK_RESET, _("Risk reset (false positive)")),
    ]

    SOURCE_RISK_ENGINE = "risk_engine"
    SOURCE_ADMIN = "admin"
    SOURCE_SYSTEM = "system"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="risk_events")
    event_type = models.CharField(max_length=32, choices=TYPE_CHOICES, db_index=True)
    source = models.CharField(max_length=32, blank=True, default="", db_index=True)
    code = models.CharField(max_length=64, blank=True, default="", db_index=True)
    reason = models.CharField(max_length=255, blank=True, default="")
    order = models.ForeignKey(
        BuyOrder, null=True, blank=True, on_delete=models.SET_NULL, related_name="risk_events"
    )
    crypto_operation = models.ForeignKey(
        CryptoOperation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="risk_events",
    )
    assessment = models.ForeignKey(
        RiskAssessment, null=True, blank=True, on_delete=models.SET_NULL, related_name="events"
    )
    actor = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    risk_score = models.PositiveSmallIntegerField(null=True, blank=True)
    risk_level = models.CharField(max_length=16, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=django_timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Risk event"
        verbose_name_plural = "Risk history"
        indexes = [
            models.Index(fields=["user", "created_at"], name="risk_event_user_created_idx"),
            models.Index(fields=["event_type", "created_at"], name="risk_event_type_created_idx"),
        ]

    def __str__(self) -> str:
        return f"RiskEvent {self.event_type} user={self.user_id} {self.code}"


class ActionSnapshot(models.Model):
    """Persisted client/action fingerprint for antifraud audit trail."""

    KIND_LOGIN = "login"
    KIND_SESSION_START = "session_start"
    KIND_CREATE_ORDER = "create_order"
    KIND_CHECKOUT = "checkout"
    KIND_CREATE_TOPUP = "create_topup"
    KIND_CREATE_WITHDRAW = "create_withdraw"
    KIND_CREATE_SUBSCRIPTION = "create_subscription"
    KIND_NFT_WITHDRAW = "nft_withdraw"
    KIND_SETTLE_PAYMENT = "settle_payment"
    KIND_FULFILL_START = "fulfill_start"
    KIND_WITHDRAW_EXECUTE = "withdraw_execute"
    KIND_CHOICES = [
        (KIND_LOGIN, _("Login")),
        (KIND_SESSION_START, _("Session start")),
        (KIND_CREATE_ORDER, _("Create order")),
        (KIND_CHECKOUT, _("Checkout")),
        (KIND_CREATE_TOPUP, _("Create top-up")),
        (KIND_CREATE_WITHDRAW, _("Create withdraw")),
        (KIND_CREATE_SUBSCRIPTION, _("Create subscription")),
        (KIND_NFT_WITHDRAW, _("NFT withdraw")),
        (KIND_SETTLE_PAYMENT, _("Settle payment")),
        (KIND_FULFILL_START, _("Fulfill start")),
        (KIND_WITHDRAW_EXECUTE, _("Withdraw execute")),
    ]

    SOURCE_API = "api"
    SOURCE_WEBHOOK = "webhook"
    SOURCE_WORKER = "worker"
    SOURCE_HUMO = "humo"
    SOURCE_CHOICES = [
        (SOURCE_API, _("API")),
        (SOURCE_WEBHOOK, _("Webhook")),
        (SOURCE_WORKER, _("Worker")),
        (SOURCE_HUMO, _("HUMO")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="action_snapshots")
    kind = models.CharField(max_length=32, choices=KIND_CHOICES, db_index=True)
    subject_type = models.CharField(max_length=32, blank=True, default="", db_index=True)
    subject_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    client_ip = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.CharField(max_length=512, blank=True, default="")
    accept_language = models.CharField(max_length=128, blank=True, default="")
    device_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    session_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    tg_platform = models.CharField(max_length=32, blank=True, default="")
    tg_version = models.CharField(max_length=32, blank=True, default="")
    telegram_id = models.BigIntegerField(null=True, blank=True)
    auth_date = models.CharField(max_length=32, blank=True, default="")
    payment_provider = models.CharField(max_length=32, blank=True, default="")
    provider_ref = models.CharField(max_length=128, blank=True, default="")
    card_id = models.CharField(max_length=64, blank=True, default="")
    raw = models.JSONField(default=dict, blank=True)
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_API, db_index=True)
    captured_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-captured_at"]
        indexes = [
            models.Index(fields=["user", "captured_at"], name="action_snap_user_captured_idx"),
            models.Index(fields=["kind", "captured_at"], name="action_snap_kind_captured_idx"),
            models.Index(fields=["subject_type", "subject_id"], name="action_snap_subject_idx"),
        ]
        verbose_name = "Action snapshot"
        verbose_name_plural = "Action snapshots"

    def __str__(self) -> str:
        return f"Snap {self.kind} user={self.user_id} @ {self.captured_at}"


class ReferralReward(models.Model):
    """One accrual event: referrer commission or invitee stage bonus for a completed buy."""

    KIND_REFERRER = "referrer"
    KIND_INVITEE_STAGE = "invitee_stage"
    KIND_CHOICES = [
        (KIND_REFERRER, _("Referrer")),
        (KIND_INVITEE_STAGE, _("Invitee stage")),
    ]

    beneficiary = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="referral_rewards_received"
    )
    source_user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="referral_rewards_generated"
    )
    order = models.ForeignKey(BuyOrder, on_delete=models.CASCADE, related_name="referral_rewards")
    kind = models.CharField(max_length=32, choices=KIND_CHOICES, db_index=True)
    stage = models.PositiveSmallIntegerField(null=True, blank=True)
    percent = models.DecimalField(max_digits=5, decimal_places=2)
    base_amount_stars = models.DecimalField(max_digits=28, decimal_places=18)
    amount_stars = models.DecimalField(max_digits=28, decimal_places=18)
    idempotency_key = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["order", "kind"], name="referral_reward_order_kind_uniq"),
        ]
        indexes = [
            models.Index(
                fields=["beneficiary", "kind", "created_at"],
                name="ref_reward_benef_kind_idx",
            ),
            models.Index(
                fields=["source_user", "kind"],
                name="ref_reward_source_kind_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount_stars} STARS → user {self.beneficiary_id}"


class RewardLedgerEntry(models.Model):
    """Append-only reward wallet journal. Balance changes only via this ledger."""

    CREDIT = "credit"
    DEBIT = "debit"
    ENTRY_TYPE_CHOICES = [(CREDIT, _("Credit")), (DEBIT, _("Debit"))]

    REASON_REFERRER = "referral_referrer"
    REASON_INVITEE_STAGE = "referral_invitee_stage"
    REASON_WITHDRAW = "reward_withdraw"
    REASON_WITHDRAW_REFUND = "reward_withdraw_refund"
    REASON_ADMIN_ADJUST = "admin_adjust"
    REASON_CLAIM = "claim"
    REASON_NFT_SALE = "nft_sale"
    REASON_ORDER_NFT = "order_nft"
    REASON_NFT_WITHDRAW_FEE = "nft_withdraw_fee"
    REASON_NFT_WITHDRAW_FEE_REFUND = "nft_withdraw_fee_refund"
    REASON_BALANCE_TOPUP = "balance_topup"
    REASON_GIFT_ORDER_REFUND = "gift_order_refund"
    REASON_REFERRAL_CLAWBACK = "referral_clawback"
    REASON_PRIZE_LEADERBOARD = "prize_leaderboard"
    REASON_PROMO_CODE = "promo_code"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reward_ledger_entries")
    entry_type = models.CharField(max_length=8, choices=ENTRY_TYPE_CHOICES)
    asset_symbol = models.CharField(max_length=16, default="STARS", db_index=True)
    amount = models.DecimalField(max_digits=28, decimal_places=18)
    reason = models.CharField(max_length=64, db_index=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    referral_reward = models.ForeignKey(
        ReferralReward,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ledger_entries",
    )
    crypto_operation = models.ForeignKey(
        CryptoOperation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ledger_entries",
    )
    claimable_reward = models.ForeignKey(
        "ClaimableReward",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ledger_entries",
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "asset_symbol", "created_at"],
                name="reward_ledger_user_asset_idx",
            ),
        ]


class ClaimableReward(models.Model):
    """Pending reward inbox — moves to RewardBalance only after user claims."""

    STATUS_PENDING = "pending"
    STATUS_CLAIMED = "claimed"
    STATUS_VOID = "void"
    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_CLAIMED, _("Claimed")),
        (STATUS_VOID, _("Void")),
    ]

    SOURCE_REFERRER = "referral_referrer"
    SOURCE_INVITEE = "referral_invitee"
    SOURCE_TASK = "task"
    SOURCE_CHOICES = [
        (SOURCE_REFERRER, _("Referral referrer")),
        (SOURCE_INVITEE, _("Referral invitee")),
        (SOURCE_TASK, _("Task")),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="claimable_rewards")
    asset_symbol = models.CharField(max_length=16, default="STARS", db_index=True)
    amount = models.DecimalField(max_digits=28, decimal_places=18)
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True
    )
    source_type = models.CharField(max_length=32, choices=SOURCE_CHOICES, db_index=True)
    source_id = models.CharField(max_length=128, blank=True, default="")
    idempotency_key = models.CharField(max_length=128, unique=True)
    title = models.CharField(max_length=128, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    claimed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "created_at"], name="claimable_user_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.source_type} {self.amount} {self.asset_symbol} ({self.status})"


class SubscriptionPlan(models.Model):
    """Monthly subscription tier — discount on buy fiat price."""

    code = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=64)
    description = models.CharField(max_length=255, blank=True, default="")
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("5"))
    price_uzs = models.DecimalField(max_digits=18, decimal_places=2)
    duration_days = models.PositiveIntegerField(default=30)
    is_enabled = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.title} (−{self.discount_percent}%)"


class SubscriptionOrder(models.Model):
    """UZS card payment for a subscription plan (no Fragment fulfill)."""

    STATUS_PENDING_PAYMENT = "pending_payment"
    STATUS_PAID = "paid"
    STATUS_CANCELLED = "cancelled"
    STATUS_EXPIRED = "expired"
    STATUS_CHOICES = [
        (STATUS_PENDING_PAYMENT, _("Pending payment")),
        (STATUS_PAID, _("Paid")),
        (STATUS_CANCELLED, _("Cancelled")),
        (STATUS_EXPIRED, _("Expired")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="subscription_orders")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(
        max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING_PAYMENT, db_index=True
    )
    fiat_currency = models.CharField(max_length=3, default="UZS")
    amount_fiat = models.DecimalField(max_digits=18, decimal_places=2)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2)
    duration_days = models.PositiveIntegerField(default=30)
    idempotency_key = models.CharField(max_length=128, unique=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=64, blank=True, default="")
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "created_at"], name="sub_order_user_status_idx"),
        ]

    def __str__(self) -> str:
        return f"Sub №{self.number} · {self.plan_id} ({self.status})"


class UserSubscription(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_EXPIRED = "expired"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, _("Active")),
        (STATUS_EXPIRED, _("Expired")),
        (STATUS_CANCELLED, _("Cancelled")),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="subscriptions")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="user_subscriptions")
    subscription_order = models.ForeignKey(
        SubscriptionOrder,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="activations",
    )
    # Immutable snapshot of plan terms at activation time — edits to SubscriptionPlan
    # must never change an already-active subscription.
    plan_code = models.CharField(max_length=32, blank=True, default="")
    plan_title = models.CharField(max_length=64, blank=True, default="")
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    price_uzs = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    duration_days = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-ends_at"]
        indexes = [
            models.Index(fields=["user", "status", "ends_at"], name="user_sub_active_idx"),
        ]

    def __str__(self) -> str:
        return f"user={self.user_id} plan={self.plan_id} until {self.ends_at}"


class TaskDefinition(models.Model):
    CADENCE_ONCE = "once"
    CADENCE_DAILY = "daily"
    CADENCE_CHOICES = [(CADENCE_ONCE, _("Once")), (CADENCE_DAILY, _("Daily"))]

    METRIC_INVITE_COUNT = "invite_count"
    METRIC_BUY_COUNT = "buy_count"
    METRIC_BOT_OPEN = "bot_open"
    METRIC_CHANNEL_JOIN = "channel_join"
    METRIC_CHOICES = [
        (METRIC_INVITE_COUNT, _("Invite count")),
        (METRIC_BUY_COUNT, _("Buy count")),
        (METRIC_BOT_OPEN, _("Bot open")),
        (METRIC_CHANNEL_JOIN, _("Channel join")),
    ]

    code = models.CharField(max_length=64, unique=True)
    title = models.CharField(max_length=128)
    description = models.CharField(max_length=255, blank=True, default="")
    cadence = models.CharField(max_length=16, choices=CADENCE_CHOICES, db_index=True)
    metric = models.CharField(max_length=32, choices=METRIC_CHOICES, db_index=True)
    target_count = models.PositiveIntegerField(default=1)
    reward_amount = models.DecimalField(max_digits=28, decimal_places=18, default=Decimal("0"))
    reward_asset = models.CharField(max_length=16, default="STARS")
    is_enabled = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    requires_proof = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.code} ({self.cadence})"


class UserTaskProgress(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_CLAIMED = "claimed"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, _("Active")),
        (STATUS_COMPLETED, _("Completed")),
        (STATUS_CLAIMED, _("Claimed")),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="task_progress")
    definition = models.ForeignKey(TaskDefinition, on_delete=models.CASCADE, related_name="progress_rows")
    period_key = models.CharField(max_length=32, blank=True, default="", db_index=True)
    progress = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "definition", "period_key"],
                name="user_task_period_uniq",
            )
        ]
        indexes = [
            models.Index(fields=["user", "status"], name="user_task_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.definition_id}:{self.period_key}={self.progress}"


class BroadcastMessage(models.Model):
    """Reusable Telegram broadcast message body (library + fixed system templates)."""

    KIND_CAMPAIGN = "campaign"
    KIND_SYSTEM = "system"
    MESSAGE_KIND_CHOICES = [
        (KIND_CAMPAIGN, _("Campaign library")),
        (KIND_SYSTEM, _("System (fixed)")),
    ]

    CONTENT_TEXT = "text"
    CONTENT_STICKER = "sticker"
    CONTENT_TYPE_CHOICES = [
        (CONTENT_TEXT, _("Text")),
        (CONTENT_STICKER, _("Sticker")),
    ]

    PARSE_HTML = "HTML"
    PARSE_MARKDOWN = "Markdown"
    PARSE_MARKDOWN_V2 = "MarkdownV2"
    PARSE_NONE = ""
    PARSE_MODE_CHOICES = [
        (PARSE_HTML, "HTML"),
        (PARSE_MARKDOWN, "Markdown"),
        (PARSE_MARKDOWN_V2, "MarkdownV2"),
        (PARSE_NONE, _("Plain text")),
    ]

    name = models.CharField(max_length=128)
    message_kind = models.CharField(
        max_length=16,
        choices=MESSAGE_KIND_CHOICES,
        default=KIND_CAMPAIGN,
        db_index=True,
    )
    system_key = models.CharField(
        max_length=64,
        blank=True,
        default=None,
        null=True,
        unique=True,
        db_index=True,
        help_text="Stable slug for automated sends (order_unpaid_reminder, prize_daily_place_1, …).",
    )
    system_group = models.CharField(
        max_length=32,
        blank=True,
        default="",
        db_index=True,
        help_text="order_system, prize_rating — for admin filters and schedule notes.",
    )
    schedule_notes = models.TextField(
        blank=True,
        default="",
        help_text="When/how this system message is sent (read-only in admin).",
    )
    webapp_page_key = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Open button target: home, stars, orders, rating, …",
    )
    content_type = models.CharField(
        max_length=16,
        choices=CONTENT_TYPE_CHOICES,
        default=CONTENT_TEXT,
        db_index=True,
        help_text="Text: localized body + buttons. Sticker: sticker_file_id only (+ optional buttons).",
    )
    text_en = models.TextField(
        blank=True,
        default="",
        help_text="English body (required for text messages).",
    )
    text_ru = models.TextField(blank=True, default="")
    text_uz = models.TextField(blank=True, default="")
    parse_mode = models.CharField(
        max_length=16,
        choices=PARSE_MODE_CHOICES,
        default=PARSE_HTML,
        blank=True,
    )
    sticker_file_id = models.CharField(
        max_length=256,
        blank=True,
        default="",
        help_text="Telegram sticker file_id. Used when content type is Sticker (text is ignored).",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not (self.system_key or "").strip():
            self.system_key = None
        super().save(*args, **kwargs)

    @property
    def is_system_message(self) -> bool:
        return self.message_kind == self.KIND_SYSTEM and bool((self.system_key or "").strip())


class SystemBroadcastDelivery(models.Model):
    """Delivery ledger for automated system messages (orders, etc.)."""

    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_SKIPPED = "skipped"
    STATUS_CHOICES = [
        (STATUS_SENT, _("Sent")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_SKIPPED, _("Skipped")),
    ]

    message = models.ForeignKey(
        BroadcastMessage,
        on_delete=models.CASCADE,
        related_name="system_deliveries",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="system_broadcast_deliveries",
    )
    buy_order = models.ForeignKey(
        "BuyOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="system_broadcast_deliveries",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_SENT,
        db_index=True,
    )
    error_detail = models.CharField(max_length=255, blank=True, default="")
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-sent_at"]
        indexes = [
            models.Index(fields=["message", "status"], name="sys_bcast_msg_status_idx"),
        ]
        verbose_name = "System broadcast delivery"
        verbose_name_plural = "System broadcast deliveries"

    def __str__(self) -> str:
        return f"{self.message_id}:{self.user_id}:{self.status}"


class BroadcastMessageButton(models.Model):
    """Preset inline button on a broadcast message (labels localized; URL from preset)."""

    PRESET_OPEN_STARPAY = "open_starpay"
    PRESET_CHOICES = [
        (PRESET_OPEN_STARPAY, _("Open StarPay")),
    ]

    message = models.ForeignKey(
        BroadcastMessage,
        on_delete=models.CASCADE,
        related_name="buttons",
    )
    preset = models.CharField(
        max_length=32,
        choices=PRESET_CHOICES,
        default=PRESET_OPEN_STARPAY,
        help_text="Built-in button. Empty labels use bot defaults per locale.",
    )
    label_en = models.CharField(max_length=64, blank=True, default="")
    label_ru = models.CharField(max_length=64, blank=True, default="")
    label_uz = models.CharField(max_length=64, blank=True, default="")
    position = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.preset}@{self.position}"


class BroadcastCampaign(models.Model):
    """Configurable Telegram broadcast campaign (audience + schedule + message order)."""

    AUDIENCE_ALL = "all"
    AUDIENCE_SELECTED = "selected"
    AUDIENCE_SINGLE = "single"
    AUDIENCE_CHOICES = [
        (AUDIENCE_ALL, _("All users")),
        (AUDIENCE_SELECTED, _("Selected users")),
        (AUDIENCE_SINGLE, _("Single user")),
    ]

    SCHEDULE_ONCE = "once"
    SCHEDULE_CYCLIC = "cyclic"
    SCHEDULE_CHOICES = [
        (SCHEDULE_ONCE, _("Once")),
        (SCHEDULE_CYCLIC, _("Cyclic")),
    ]

    UNIT_MINUTES = "minutes"
    UNIT_HOURS = "hours"
    UNIT_DAYS = "days"
    UNIT_WEEKS = "weeks"
    UNIT_MONTHS = "months"
    INTERVAL_UNIT_CHOICES = [
        (UNIT_MINUTES, _("Minutes")),
        (UNIT_HOURS, _("Hours")),
        (UNIT_DAYS, _("Days")),
        (UNIT_WEEKS, _("Weeks")),
        (UNIT_MONTHS, _("Months")),
    ]

    name = models.CharField(max_length=128)
    is_active = models.BooleanField(default=False, db_index=True)

    audience_mode = models.CharField(
        max_length=16,
        choices=AUDIENCE_CHOICES,
        default=AUDIENCE_ALL,
        help_text="Base set of recipients. Filters below (inactive_only) always apply on top.",
    )
    audience_users = models.ManyToManyField(
        User,
        blank=True,
        related_name="broadcast_campaigns",
    )

    inactive_only = models.BooleanField(
        default=False,
        help_text=(
            "If enabled, only users with NO recent bot interaction AND NO recent website "
            "activity (Mini App sessions / login) past the threshold — or who never "
            "interacted. Anyone who used bot OR site within the window is skipped."
        ),
    )
    inactive_unit = models.CharField(
        max_length=16,
        choices=INTERVAL_UNIT_CHOICES,
        default=UNIT_DAYS,
        blank=True,
    )
    inactive_value = models.PositiveIntegerField(
        default=7,
        help_text="Strictly more than this many units of inactivity (e.g. 7 days → last seen before now−7d).",
    )
    once_per_inactivity = models.BooleanField(
        default=True,
        help_text=(
            "With inactive filter: after a successful send, wait another full inactive "
            "window before reminding the same still-idle user (e.g. every 7 days while "
            "they stay inactive). If they come back and go idle again, they can be "
            "notified as soon as they pass the inactive threshold. Ignored when "
            "inactive_only is off."
        ),
    )

    schedule_mode = models.CharField(
        max_length=16,
        choices=SCHEDULE_CHOICES,
        default=SCHEDULE_ONCE,
    )
    interval_unit = models.CharField(
        max_length=16,
        choices=INTERVAL_UNIT_CHOICES,
        default=UNIT_DAYS,
        blank=True,
    )
    interval_value = models.PositiveIntegerField(
        default=1,
        help_text="Required for cyclic campaigns.",
    )

    next_run_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    once_completed_at = models.DateTimeField(null=True, blank=True)

    min_gap_seconds = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Minimum pause between messages to the same user in one run. "
            "Global send rate is also capped conservatively to reduce Telegram flood risk."
        ),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["is_active", "next_run_at"], name="bcast_active_nextrun_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class BroadcastCampaignMessage(models.Model):
    """Ordered link of a library message into a campaign."""

    campaign = models.ForeignKey(
        BroadcastCampaign,
        on_delete=models.CASCADE,
        related_name="campaign_messages",
    )
    message = models.ForeignKey(
        BroadcastMessage,
        on_delete=models.PROTECT,
        related_name="campaign_links",
    )
    position = models.PositiveIntegerField(default=0, db_index=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "message"],
                name="bcast_campaign_message_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.campaign_id}:{self.position}:{self.message_id}"


class BroadcastRun(models.Model):
    """One execution of a campaign."""

    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_RUNNING, _("Running")),
        (STATUS_COMPLETED, _("Completed")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_CANCELLED, _("Cancelled")),
    ]

    campaign = models.ForeignKey(
        BroadcastCampaign,
        on_delete=models.CASCADE,
        related_name="runs",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    targeted_count = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    error_detail = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["campaign", "status"], name="bcast_run_campaign_status_idx"),
        ]

    def __str__(self) -> str:
        return f"run:{self.pk}:{self.campaign_id}:{self.status}"


class BroadcastDelivery(models.Model):
    """Per-user per-message delivery ledger within a run."""

    STATUS_QUEUED = "queued"
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_SKIPPED = "skipped"
    STATUS_CHOICES = [
        (STATUS_QUEUED, _("Queued")),
        (STATUS_SENT, _("Sent")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_SKIPPED, _("Skipped")),
    ]

    run = models.ForeignKey(
        BroadcastRun,
        on_delete=models.CASCADE,
        related_name="deliveries",
    )
    campaign = models.ForeignKey(
        BroadcastCampaign,
        on_delete=models.CASCADE,
        related_name="deliveries",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="broadcast_deliveries",
    )
    message = models.ForeignKey(
        BroadcastMessage,
        on_delete=models.PROTECT,
        related_name="deliveries",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_QUEUED,
        db_index=True,
    )
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_detail = models.CharField(max_length=255, blank=True, default="")
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["run", "user", "message"],
                name="bcast_delivery_run_user_msg_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "status"], name="bcast_delivery_run_status_idx"),
            models.Index(fields=["user", "sent_at"], name="bcast_delivery_user_sent_idx"),
        ]

    def __str__(self) -> str:
        return f"delivery:{self.pk}:{self.status}"


class PrizeSlotConfig(models.Model):
    """Admin template for weekly prize-leaderboard awards (places 1/2/3/others)."""

    BOARD_BUYERS = "buyers"
    BOARD_REFERRALS = "referrals"
    BOARD_CHOICES = (
        (BOARD_BUYERS, _("Buyer leaderboard")),
        (BOARD_REFERRALS, _("Referral leaderboard")),
    )

    PLACE_OTHERS = 0
    PLACE_CHOICES = (
        (1, _("1st place")),
        (2, _("2nd place")),
        (3, _("3rd place")),
        (PLACE_OTHERS, _("Others (4+)")),
    )

    KIND_STARS = "stars"
    KIND_GIFT = "gift"
    KIND_NFT = "nft"
    KIND_PREMIUM = "premium"
    KIND_CHOICES = (
        (KIND_STARS, _("Stars")),
        (KIND_GIFT, _("Gift")),
        (KIND_NFT, _("NFT")),
        (KIND_PREMIUM, _("Premium")),
    )

    PREMIUM_MONTHS_CHOICES = (
        (3, _("3 months")),
        (6, _("6 months")),
        (12, _("12 months")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    board = models.CharField(
        max_length=16,
        choices=BOARD_CHOICES,
        default=BOARD_BUYERS,
        db_index=True,
    )
    place = models.PositiveSmallIntegerField(choices=PLACE_CHOICES, db_index=True)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=KIND_STARS)
    stars_amount = models.PositiveIntegerField(
        default=0,
        help_text="Stars credited to reward balance when kind=stars.",
    )
    premium_months = models.PositiveSmallIntegerField(
        choices=PREMIUM_MONTHS_CHOICES,
        null=True,
        blank=True,
        help_text="Premium duration shown on the leaderboard chip. Display only — not granted to inventory.",
    )
    telegram_gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="prize_slots",
    )
    nft_asset = models.ForeignKey(
        "NftAsset",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="prize_slots",
        help_text="Optional NFT template/asset for kind=nft (assigned on payout if available).",
    )
    label_override = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Optional prize chip label (e.g. +500). Empty → auto from kind.",
    )
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["board", "place"]
        verbose_name = "Prize leaderboard slot"
        verbose_name_plural = "Prize leaderboard slots"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "place"],
                name="prize_slot_board_place_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"prize-slot board={self.board} place={self.place} kind={self.kind}"

    def clean(self):
        from django.core.exceptions import ValidationError

        errors: dict[str, str] = {}
        if self.kind == self.KIND_STARS:
            if int(self.stars_amount or 0) <= 0:
                errors["stars_amount"] = "Set stars amount for kind=stars."
        elif self.kind == self.KIND_GIFT:
            if self.telegram_gift_id is None:
                errors["telegram_gift"] = "Pick a Telegram gift for kind=gift."
        elif self.kind == self.KIND_NFT:
            if self.nft_asset_id is None:
                errors["nft_asset"] = "Pick an NFT asset for kind=nft."
        elif self.kind == self.KIND_PREMIUM:
            if self.premium_months not in {3, 6, 12}:
                errors["premium_months"] = "Pick 3 / 6 / 12 months for kind=premium."
        if errors:
            raise ValidationError(errors)


class PrizeContestWeek(models.Model):
    """Immutable weekly prize contest window (Asia/Tashkent calendar week)."""

    BOARD_BUYERS = PrizeSlotConfig.BOARD_BUYERS
    BOARD_REFERRALS = PrizeSlotConfig.BOARD_REFERRALS
    BOARD_CHOICES = PrizeSlotConfig.BOARD_CHOICES

    STATUS_OPEN = "open"
    STATUS_CLOSED = "closed"
    STATUS_PAID_OUT = "paid_out"
    STATUS_CHOICES = (
        (STATUS_OPEN, _("Open")),
        (STATUS_CLOSED, _("Closed")),
        (STATUS_PAID_OUT, _("Paid out")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    board = models.CharField(
        max_length=16,
        choices=BOARD_CHOICES,
        default=BOARD_BUYERS,
        db_index=True,
    )
    week_key = models.CharField(max_length=16, db_index=True)
    starts_at = models.DateTimeField(db_index=True)
    ends_at = models.DateTimeField(db_index=True)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_OPEN,
        db_index=True,
    )
    results_channel_chat_id = models.BigIntegerField(null=True, blank=True)
    results_channel_message_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-starts_at"]
        verbose_name = "Prize contest week"
        verbose_name_plural = "Prize contest weeks"
        constraints = [
            models.UniqueConstraint(
                fields=["board", "week_key"],
                name="prize_week_board_key_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.board}:{self.week_key} · {self.status}"


class PrizeLeaderboardDailyPlace(models.Model):
    """Viewer-local calendar day snapshot of weekly prize rank (for daily bot nudges)."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="prize_daily_places",
    )
    contest_week = models.ForeignKey(
        PrizeContestWeek,
        on_delete=models.CASCADE,
        related_name="daily_places",
    )
    week_key = models.CharField(max_length=16, db_index=True)
    local_date = models.DateField(db_index=True)
    place = models.PositiveIntegerField(
        default=0,
        help_text="1-based rank in the prize week; 0 = outside top leaderboard slice.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("user", "week_key", "local_date"),)
        indexes = [
            models.Index(fields=["week_key", "local_date", "place"]),
        ]
        verbose_name = "Prize daily place"
        verbose_name_plural = "Prize daily places"

    def __str__(self) -> str:
        return f"{self.user_id}:{self.week_key}:{self.local_date}={self.place}"


class PrizeLeaderboardNotifyLog(models.Model):
    """Idempotent log for prize leaderboard Telegram notifications."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="prize_notify_logs",
    )
    week_key = models.CharField(max_length=16, db_index=True)
    notify_key = models.CharField(max_length=64, db_index=True)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (("user", "week_key", "notify_key"),)
        verbose_name = "Prize notify log"
        verbose_name_plural = "Prize notify logs"

    def __str__(self) -> str:
        return f"{self.user_id}:{self.week_key}:{self.notify_key}"


class UserGift(models.Model):
    """User-owned ordinary Telegram gift in inventory (never mixed with UserNft)."""

    SOURCE_PRIZE = "prize"
    SOURCE_SPEND = "spend"
    SOURCE_ADMIN = "admin"
    SOURCE_GIVEAWAY = "giveaway"
    SOURCE_CHOICES = (
        (SOURCE_PRIZE, _("Prize leaderboard")),
        (SOURCE_SPEND, _("Spend rewards")),
        (SOURCE_ADMIN, _("Admin")),
        (SOURCE_GIVEAWAY, _("Giveaway")),
    )

    STATUS_IN_INVENTORY = "in_inventory"
    STATUS_WITHDRAWING = "withdrawing"
    STATUS_WITHDRAWN = "withdrawn"
    STATUS_CHOICES = (
        (STATUS_IN_INVENTORY, _("In inventory")),
        (STATUS_WITHDRAWING, _("Withdrawing")),
        (STATUS_WITHDRAWN, _("Withdrawn")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="owned_gifts")
    telegram_gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.PROTECT,
        related_name="user_gifts",
    )
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_PRIZE, db_index=True)
    status = models.CharField(
        max_length=24,
        choices=STATUS_CHOICES,
        default=STATUS_IN_INVENTORY,
        db_index=True,
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "User gift"
        verbose_name_plural = "User gifts"
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["source", "status"]),
        ]

    def __str__(self) -> str:
        return f"gift:{self.telegram_gift_id} · {self.status}"


class UserGiftEvent(models.Model):
    """Gift inventory timeline — credit, withdraw, errors (parallel to UserNftEvent)."""

    KIND_CREDITED = "credited"
    KIND_WITHDRAW_STARTED = "withdraw_started"
    KIND_WITHDRAWN = "withdrawn"
    KIND_WITHDRAW_FAILED = "withdraw_failed"
    KIND_CHOICES = (
        (KIND_CREDITED, _("Credited")),
        (KIND_WITHDRAW_STARTED, _("Withdraw started")),
        (KIND_WITHDRAWN, _("Withdrawn")),
        (KIND_WITHDRAW_FAILED, _("Withdraw failed")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="gift_events")
    user_gift = models.ForeignKey(
        UserGift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    gift_row_id = models.UUIDField(db_index=True)
    catalog_gift_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    title_snapshot = models.CharField(max_length=128, blank=True, default="")
    kind = models.CharField(max_length=24, choices=KIND_CHOICES, db_index=True)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "User gift event"
        verbose_name_plural = "User gift events"
        indexes = [models.Index(fields=["user", "-created_at"])]


class UserPremiumGrant(models.Model):
    """Premium months held in inventory (prize / admin) until redeemed manually."""

    SOURCE_PRIZE = "prize"
    SOURCE_ADMIN = "admin"
    SOURCE_CHOICES = (
        (SOURCE_PRIZE, _("Prize leaderboard")),
        (SOURCE_ADMIN, _("Admin")),
    )

    STATUS_IN_INVENTORY = "in_inventory"
    STATUS_REDEEMING = "redeeming"
    STATUS_REDEEMED = "redeemed"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_IN_INVENTORY, _("In inventory")),
        (STATUS_REDEEMING, _("Redeeming")),
        (STATUS_REDEEMED, _("Redeemed")),
        (STATUS_FAILED, _("Failed")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="premium_grants")
    premium_months = models.PositiveSmallIntegerField(
        choices=PrizeSlotConfig.PREMIUM_MONTHS_CHOICES,
    )
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_PRIZE, db_index=True)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_IN_INVENTORY,
        db_index=True,
    )
    metadata = models.JSONField(default=dict, blank=True)
    prize_award = models.OneToOneField(
        "PrizeAward",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="premium_grant",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "User premium grant"
        verbose_name_plural = "User premium grants"
        indexes = [models.Index(fields=["user", "status"])]


class UserPremiumEvent(models.Model):
    """Premium inventory timeline."""

    KIND_CREDITED = "credited"
    KIND_REDEEM_STARTED = "redeem_started"
    KIND_REDEEMED = "redeemed"
    KIND_REDEEM_FAILED = "redeem_failed"
    KIND_CHOICES = (
        (KIND_CREDITED, _("Credited")),
        (KIND_REDEEM_STARTED, _("Redeem started")),
        (KIND_REDEEMED, _("Redeemed")),
        (KIND_REDEEM_FAILED, _("Redeem failed")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    number = models.PositiveBigIntegerField(unique=True, db_index=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="premium_events")
    grant = models.ForeignKey(
        UserPremiumGrant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    grant_row_id = models.UUIDField(db_index=True)
    premium_months = models.PositiveSmallIntegerField(default=0)
    kind = models.CharField(max_length=24, choices=KIND_CHOICES, db_index=True)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "User premium event"
        verbose_name_plural = "User premium events"
        indexes = [models.Index(fields=["user", "-created_at"])]


class PrizeAward(models.Model):
    """One payout row per user×week×place for the prize leaderboard."""

    KIND_STARS = PrizeSlotConfig.KIND_STARS
    KIND_GIFT = PrizeSlotConfig.KIND_GIFT
    KIND_NFT = PrizeSlotConfig.KIND_NFT
    KIND_PREMIUM = PrizeSlotConfig.KIND_PREMIUM
    KIND_CHOICES = PrizeSlotConfig.KIND_CHOICES

    STATUS_PENDING = "pending"
    STATUS_CREDITED = "credited"
    STATUS_INVENTORY = "inventory"
    STATUS_FAILED = "failed"
    STATUS_SKIPPED = "skipped"
    STATUS_CHOICES = (
        (STATUS_PENDING, _("Pending")),
        (STATUS_CREDITED, _("Stars credited")),
        (STATUS_INVENTORY, _("In inventory")),
        (STATUS_FAILED, _("Failed")),
        (STATUS_SKIPPED, _("Skipped")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contest_week = models.ForeignKey(
        PrizeContestWeek,
        on_delete=models.CASCADE,
        related_name="awards",
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="prize_awards")
    place = models.PositiveIntegerField(db_index=True)
    total_spent = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    stars_amount = models.PositiveIntegerField(default=0)
    premium_months = models.PositiveSmallIntegerField(
        choices=PrizeSlotConfig.PREMIUM_MONTHS_CHOICES,
        null=True,
        blank=True,
        help_text="Copied from slot when kind=premium. Display-only; payout marks skipped.",
    )
    telegram_gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prize_awards",
    )
    nft_asset = models.ForeignKey(
        "NftAsset",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prize_awards",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    idempotency_key = models.CharField(max_length=128, unique=True)
    reward_ledger_entry = models.ForeignKey(
        RewardLedgerEntry,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prize_awards",
    )
    user_gift = models.ForeignKey(
        UserGift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prize_awards",
    )
    user_nft = models.ForeignKey(
        UserNft,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prize_awards",
    )
    failure_code = models.CharField(max_length=64, blank=True, default="")
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    miniapp_win_toast_ack_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="When the user dismissed the post-week win toast in the Mini App.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["contest_week", "place"]
        verbose_name = "Prize award"
        verbose_name_plural = "Prize awards"
        constraints = [
            models.UniqueConstraint(
                fields=["contest_week", "user", "place"],
                name="prize_award_week_user_place_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["contest_week", "status"]),
        ]

    def __str__(self) -> str:
        return f"award:{self.contest_week.week_key}#{self.place} · {self.status}"


class GiveawayTicketBalance(models.Model):
    """Per-user giveaway ticket wallet (separate from STARS RewardBalance)."""

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="giveaway_ticket_balance",
    )
    available = models.PositiveIntegerField(default=0)
    lifetime_earned = models.PositiveIntegerField(default=0)
    spend_remainder_uzs = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="UZS spend carried toward the next ticket (below threshold).",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Giveaway ticket balance"
        verbose_name_plural = "Giveaway ticket balances"

    def __str__(self) -> str:
        return f"user={self.user_id} tickets={self.available}"


class GiveawayTicketLedgerEntry(models.Model):
    """Append-only giveaway ticket accrual journal (one row per credited order)."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="giveaway_ticket_ledger_entries",
    )
    order = models.ForeignKey(
        BuyOrder,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="giveaway_ticket_ledger_entries",
    )
    tickets = models.PositiveIntegerField(default=0)
    spend_uzs = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    remainder_before_uzs = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    remainder_after_uzs = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    threshold_uzs = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    idempotency_key = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Giveaway ticket ledger entry"
        verbose_name_plural = "Giveaway ticket ledger entries"
        indexes = [
            models.Index(fields=["user", "created_at"], name="gwt_ledger_user_created_idx"),
        ]

    def __str__(self) -> str:
        return f"+{self.tickets} tickets · {self.idempotency_key}"


class Giveaway(models.Model):
    """Ticket-weighted prize draw configured in admin."""

    STATUS_DRAFT = "draft"
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = (
        (STATUS_DRAFT, _("Draft")),
        (STATUS_ACTIVE, _("Active")),
        (STATUS_COMPLETED, _("Completed")),
        (STATUS_CANCELLED, _("Cancelled")),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ends_at = models.DateTimeField(db_index=True)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        db_index=True,
    )
    min_tickets_per_entry = models.PositiveSmallIntegerField(default=1)
    ticket_pool_total = models.PositiveIntegerField(
        default=0,
        help_text="Denormalized sum of tickets spent on entries (for sorting).",
    )
    participant_count = models.PositiveIntegerField(
        default=0,
        help_text="Denormalized count of users with at least one entry.",
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    drawn_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-ends_at"]
        verbose_name = "Giveaway"
        verbose_name_plural = "Giveaways"
        indexes = [
            models.Index(fields=["status", "ends_at"], name="giveaway_status_ends_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.ends_at:%Y-%m-%d %H:%M} · {self.status}"


class GiveawayPrize(models.Model):
    """One inventory Telegram gift slot in a giveaway."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    giveaway = models.ForeignKey(
        Giveaway,
        on_delete=models.CASCADE,
        related_name="prizes",
    )
    telegram_gift = models.ForeignKey(
        TelegramGift,
        on_delete=models.PROTECT,
        related_name="giveaway_prizes",
    )
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    snapshot_taken_at = models.DateTimeField(null=True, blank=True)
    snapshot_telegram_gift_id = models.CharField(max_length=64, blank=True, default="")
    snapshot_star_count = models.PositiveIntegerField(null=True, blank=True)
    snapshot_title_en = models.CharField(max_length=128, blank=True, default="")
    snapshot_title_ru = models.CharField(max_length=128, blank=True, default="")
    snapshot_title_uz = models.CharField(max_length=128, blank=True, default="")
    snapshot_is_animated = models.BooleanField(null=True, blank=True)
    snapshot_media_revision = models.ForeignKey(
        "GiftMediaRevision",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    snapshot_preview_url = models.CharField(max_length=512, blank=True, default="")
    snapshot_thumb_url = models.CharField(max_length=512, blank=True, default="")
    snapshot_animated_url = models.CharField(max_length=512, blank=True, default="")

    class Meta:
        ordering = ["sort_order", "created_at"]
        verbose_name = "Giveaway prize"
        verbose_name_plural = "Giveaway prizes"

    def __str__(self) -> str:
        return f"prize:{self.telegram_gift_id} · sort={self.sort_order}"

    def clean(self):
        from django.core.exceptions import ValidationError

        gift = self.telegram_gift
        if gift is None:
            return
        if self.pk:
            previous_gift_id = (
                GiveawayPrize.objects.filter(pk=self.pk)
                .values_list("telegram_gift_id", flat=True)
                .first()
            )
            if previous_gift_id == gift.pk:
                return
        if not gift.is_available or not gift.titles_complete():
            raise ValidationError(
                {"telegram_gift": "Pick an available Telegram gift with all titles filled."}
            )


class GiveawayParticipation(models.Model):
    """Per-user ticket weight in one giveaway."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    giveaway = models.ForeignKey(
        Giveaway,
        on_delete=models.CASCADE,
        related_name="participations",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="giveaway_participations",
    )
    tickets_total = models.PositiveIntegerField(default=0)
    first_entered_at = models.DateTimeField(auto_now_add=True)
    last_entered_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = (("giveaway", "user"),)
        verbose_name = "Giveaway participation"
        verbose_name_plural = "Giveaway participations"
        indexes = [
            models.Index(
                fields=["giveaway", "-tickets_total"],
                name="giveaway_part_gw_tickets_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"gw={self.giveaway_id} user={self.user_id} tickets={self.tickets_total}"


class GiveawayEntry(models.Model):
    """Audit row for each participate action."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    giveaway = models.ForeignKey(
        Giveaway,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="giveaway_entries",
    )
    tickets = models.PositiveIntegerField()
    idempotency_key = models.CharField(max_length=128, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Giveaway entry"
        verbose_name_plural = "Giveaway entries"
        indexes = [
            models.Index(fields=["giveaway", "user", "created_at"], name="giveaway_entry_gw_user_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["idempotency_key"],
                condition=~models.Q(idempotency_key=""),
                name="giveaway_entry_idempotency_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"gw={self.giveaway_id} user={self.user_id} tickets={self.tickets}"


class GiveawayWinner(models.Model):
    """Draw outcome — one prize assigned to one user."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    giveaway = models.ForeignKey(
        Giveaway,
        on_delete=models.CASCADE,
        related_name="winners",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="giveaway_wins",
    )
    giveaway_prize = models.ForeignKey(
        GiveawayPrize,
        on_delete=models.PROTECT,
        related_name="winners",
    )
    place = models.PositiveIntegerField()
    user_gift = models.ForeignKey(
        UserGift,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="giveaway_wins",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["place"]
        unique_together = (("giveaway", "giveaway_prize"),)
        verbose_name = "Giveaway winner"
        verbose_name_plural = "Giveaway winners"
        indexes = [
            models.Index(fields=["giveaway", "place"], name="giveaway_winner_gw_place_idx"),
        ]

    def __str__(self) -> str:
        return f"gw={self.giveaway_id} place={self.place} user={self.user_id}"


class PromoCode(models.Model):
    """Marketing promo code — v1 grants Stars to reward balance only."""

    KIND_STARS = "stars"
    KIND_CHOICES = ((KIND_STARS, _("Stars")),)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=16, unique=True, db_index=True)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=KIND_STARS)
    stars_amount = models.PositiveIntegerField()
    max_redemptions = models.PositiveIntegerField(
        null=True,
        blank=True,
    )
    redemption_count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="promo_codes_ended",
    )
    internal_note = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Promo code"
        verbose_name_plural = "Promo codes"

    def __str__(self) -> str:
        return self.code


class PromoCodeRedemption(models.Model):
    """One successful activation per user per promo code."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    promo_code = models.ForeignKey(
        PromoCode,
        on_delete=models.CASCADE,
        related_name="redemptions",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="promo_code_redemptions",
    )
    stars_amount = models.PositiveIntegerField()
    reward_ledger_entry = models.ForeignKey(
        RewardLedgerEntry,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="promo_redemptions",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Promo code redemption"
        verbose_name_plural = "Promo code redemptions"
        constraints = [
            models.UniqueConstraint(
                fields=["promo_code", "user"],
                name="promo_redemption_code_user_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "created_at"], name="promo_red_user_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.promo_code_id} · user {self.user_id}"


class Partner(models.Model):
    """Console partner. Its settings never touch the StarPay singletons."""

    external_id = models.CharField(_("Partner ID"), max_length=64, unique=True)
    name = models.CharField(_("Partner name"), max_length=128, blank=True, default="")
    username = models.CharField(_("Username"), max_length=32, blank=True, default="")
    is_blocked = models.BooleanField(_("Blocked"), default=False)
    is_frozen = models.BooleanField(_("Frozen (read-only)"), default=False)
    # Deleted partners stay as tombstones: order history and debt point at them.
    deleted_at = models.DateTimeField(_("Deleted at"), null=True, blank=True)
    notify_telegram = models.CharField(_("Notification username"), max_length=64, blank=True, default="")
    notify_telegram_id = models.BigIntegerField(null=True, blank=True)
    # Set by StarPay staff. Empty limit = the partner receives no orders.
    max_order_amount_uzs = models.DecimalField(
        _("Max order amount (UZS)"), max_digits=18, decimal_places=2, null=True, blank=True
    )
    max_open_orders = models.PositiveIntegerField(
        _("Orders in progress"),
        default=1,
        validators=[MinValueValidator(1)],
        help_text=_("Unpaid and processing orders this partner may hold at once. Main StarPay is not limited."),
    )
    commission_percent = models.DecimalField(
        _("Default commission %"),
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    commission_stars_percent = models.DecimalField(
        _("Stars commission %"),
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    commission_premium_percent = models.DecimalField(
        _("Premium commission %"),
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    commission_gifts_percent = models.DecimalField(
        _("Gifts commission %"),
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    debt_limit_uzs = models.DecimalField(
        _("Debt limit (UZS)"),
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text=_("Unpaid commission at or above this amount freezes the partner until they pay. Empty disables it."),
    )
    FREEZE_DEBT = "debt"
    FREEZE_ADMIN = "admin"
    freeze_reason = models.CharField(
        _("Freeze reason"),
        max_length=16,
        blank=True,
        default="",
        help_text=_("debt is lifted after payment. admin stays until staff unfreeze the partner."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    COMMISSION_PRODUCTS = ("stars", "premium", "gifts")

    @property
    def accepts_orders(self) -> bool:
        return not (self.is_blocked or self.is_frozen or self.deleted_at)

    def commission_for(self, product: str) -> Decimal:
        override = None
        if product in self.COMMISSION_PRODUCTS:
            override = getattr(self, f"commission_{product}_percent")
        return self.commission_percent if override is None else override

    class Meta:
        ordering = ["id"]
        verbose_name = _("Partner")
        verbose_name_plural = _("Partners")

    def __str__(self) -> str:
        return self.external_id


class PartnerCard(models.Model):
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="cards")
    brand = models.CharField(max_length=16, choices=PaymentCard.BRAND_CHOICES, default=PaymentCard.BRAND_HUMO)
    number_encrypted = models.TextField(blank=True, default="")
    first_name = models.CharField(max_length=64, blank=True, default="")
    last_name = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = _("Partner card")
        verbose_name_plural = _("Partner cards")

    @property
    def number(self) -> str:
        return decrypt_text(self.number_encrypted) if self.number_encrypted else ""

    @number.setter
    def number(self, value: str) -> None:
        self.number_encrypted = encrypt_text(value) if value else ""

    @property
    def last4(self) -> str:
        digits = "".join(ch for ch in self.number if ch.isdigit())
        return digits[-4:] if len(digits) >= 4 else digits

    @property
    def holder_name(self) -> str:
        return f"{(self.first_name or '').strip()} {(self.last_name or '').strip()}".strip()


class PartnerWallet(models.Model):
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="wallets")
    version = models.CharField(max_length=16, default="V5R1")
    address = models.CharField(max_length=128)
    mnemonic_encrypted = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = _("Partner wallet")
        verbose_name_plural = _("Partner wallets")
        constraints = [
            models.UniqueConstraint(fields=["partner", "address"], name="partnerwallet_unique_address"),
        ]

    def set_mnemonic(self, value: str) -> None:
        self.mnemonic_encrypted = encrypt_text(value) if value else ""


class PartnerTelegramAccount(models.Model):
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="telegram_accounts")
    phone_encrypted = models.TextField(blank=True, default="")
    roles = models.JSONField(default=list, blank=True)
    is_authorized = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        verbose_name = _("Partner Telegram account")
        verbose_name_plural = _("Partner Telegram accounts")

    @property
    def phone(self) -> str:
        return decrypt_text(self.phone_encrypted) if self.phone_encrypted else ""

    @phone.setter
    def phone(self, value: str) -> None:
        self.phone_encrypted = encrypt_text(value) if value else ""

    @property
    def masked_phone(self) -> str:
        digits = "".join(ch for ch in self.phone if ch.isdigit())
        if digits.startswith("998") and len(digits) >= 12:
            return f"+998 {digits[3:5]} ••• •• {digits[10:12]}"
        return f"+{digits[:3]} ••• {digits[-2:]}" if len(digits) >= 6 else ""
