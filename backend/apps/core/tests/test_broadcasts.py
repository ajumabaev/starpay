"""Tests for Telegram broadcast campaigns."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.broadcasts import (
    campaign_is_due,
    finish_run_schedule,
    process_run,
    resolve_audience,
    start_campaign_run,
    tick_due_campaigns,
)
from apps.core.models import (
    BroadcastCampaign,
    BroadcastCampaignMessage,
    BroadcastDelivery,
    BroadcastMessage,
    BroadcastRun,
    User,
)
from apps.core.services import get_or_create_app_config


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class BroadcastAudienceTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.never = User.objects.create_user(username="tg_bc_never", telegram_id=910001)
        self.bot_only = User.objects.create_user(
            username="tg_bc_bot",
            telegram_id=910002,
            last_bot_interaction_at=self.now - timedelta(hours=1),
        )
        self.app_only = User.objects.create_user(
            username="tg_bc_app",
            telegram_id=910003,
            last_miniapp_at=self.now - timedelta(hours=1),
        )
        self.both_old = User.objects.create_user(
            username="tg_bc_old",
            telegram_id=910004,
            last_bot_interaction_at=self.now - timedelta(days=40),
            last_miniapp_at=self.now - timedelta(days=40),
            last_login=self.now - timedelta(days=40),
        )
        self.no_tg = User.objects.create_user(username="tg_bc_notg", telegram_id=None)
        self.campaign = BroadcastCampaign.objects.create(
            name="inactive-filter",
            audience_mode=BroadcastCampaign.AUDIENCE_ALL,
            inactive_only=True,
            inactive_unit=BroadcastCampaign.UNIT_DAYS,
            inactive_value=7,
        )

    def test_inactive_includes_never_and_both_old(self):
        ids = set(resolve_audience(self.campaign).values_list("id", flat=True))
        self.assertIn(self.never.id, ids)
        self.assertIn(self.both_old.id, ids)
        self.assertNotIn(self.bot_only.id, ids)
        self.assertNotIn(self.app_only.id, ids)
        self.assertNotIn(self.no_tg.id, ids)

    def test_recent_analytics_session_excludes_even_if_fields_stale(self):
        """Website sessions in AnalyticsEvent count as activity (bot OR site)."""
        from apps.core.models import AnalyticsEvent

        stale = User.objects.create_user(
            username="tg_bc_stale_fields",
            telegram_id=910020,
            last_bot_interaction_at=self.now - timedelta(days=40),
            last_miniapp_at=self.now - timedelta(days=40),
            last_login=self.now - timedelta(days=40),
        )
        AnalyticsEvent.objects.create(
            user=stale,
            event_type="session_start",
            session_id="s1",
            source=AnalyticsEvent.SOURCE_WEB,
        )
        # auto_now_add bypass: force recent created_at
        AnalyticsEvent.objects.filter(user=stale).update(created_at=self.now - timedelta(hours=2))
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(self.campaign).values_list("id", flat=True))
        self.assertNotIn(stale.id, ids)
        self.assertIn(self.never.id, ids)

    def test_inactive_is_strictly_more_than_n_days(self):
        """7 days means last seen < now−7d (more than 7 days), not exactly 7 days."""
        exactly_7d = User.objects.create_user(
            username="tg_bc_exact7",
            telegram_id=910010,
            last_bot_interaction_at=self.now - timedelta(days=7),
            last_miniapp_at=self.now - timedelta(days=7),
            last_login=self.now - timedelta(days=7),
        )
        more_than_7d = User.objects.create_user(
            username="tg_bc_over7",
            telegram_id=910011,
            last_bot_interaction_at=self.now - timedelta(days=7, seconds=1),
            last_miniapp_at=self.now - timedelta(days=7, seconds=1),
            last_login=self.now - timedelta(days=7, seconds=1),
        )
        almost_7d = User.objects.create_user(
            username="tg_bc_under7",
            telegram_id=910012,
            last_bot_interaction_at=self.now - timedelta(days=7) + timedelta(seconds=1),
            last_miniapp_at=self.now - timedelta(days=7) + timedelta(seconds=1),
            last_login=self.now - timedelta(days=7) + timedelta(seconds=1),
        )
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(self.campaign).values_list("id", flat=True))
        self.assertNotIn(exactly_7d.id, ids)
        self.assertIn(more_than_7d.id, ids)
        self.assertNotIn(almost_7d.id, ids)

    def test_selected_audience(self):
        c = BroadcastCampaign.objects.create(
            name="selected",
            audience_mode=BroadcastCampaign.AUDIENCE_SELECTED,
            inactive_only=False,
        )
        c.audience_users.add(self.bot_only, self.never)
        ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertEqual(ids, {self.bot_only.id, self.never.id})

    def test_single_audience(self):
        c = BroadcastCampaign.objects.create(
            name="single",
            audience_mode=BroadcastCampaign.AUDIENCE_SINGLE,
        )
        c.audience_users.add(self.app_only)
        ids = list(resolve_audience(c).values_list("id", flat=True))
        self.assertEqual(ids, [self.app_only.id])

    def test_all_without_inactive_includes_active_users(self):
        c = BroadcastCampaign.objects.create(
            name="all-plain",
            audience_mode=BroadcastCampaign.AUDIENCE_ALL,
            inactive_only=False,
        )
        ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertIn(self.never.id, ids)
        self.assertIn(self.bot_only.id, ids)
        self.assertIn(self.app_only.id, ids)
        self.assertIn(self.both_old.id, ids)
        self.assertNotIn(self.no_tg.id, ids)

    def test_all_plus_inactive_still_filters_strictly(self):
        """All users + inactive_only → inactive filter is AND, not ignored."""
        c = BroadcastCampaign.objects.create(
            name="all-inactive",
            audience_mode=BroadcastCampaign.AUDIENCE_ALL,
            inactive_only=True,
            inactive_unit=BroadcastCampaign.UNIT_DAYS,
            inactive_value=7,
        )
        # leftover M2M must not widen audience when mode is all
        c.audience_users.add(self.bot_only)
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertIn(self.never.id, ids)
        self.assertIn(self.both_old.id, ids)
        self.assertNotIn(self.bot_only.id, ids)

    def test_once_per_inactivity_skips_recent_send_while_still_idle(self):
        """Still idle after notify → skip until another full inactive window since last send."""
        from apps.core.models import BroadcastDelivery, BroadcastRun

        c = BroadcastCampaign.objects.create(
            name="reengage",
            audience_mode=BroadcastCampaign.AUDIENCE_ALL,
            inactive_only=True,
            inactive_unit=BroadcastCampaign.UNIT_DAYS,
            inactive_value=7,
            once_per_inactivity=True,
            schedule_mode=BroadcastCampaign.SCHEDULE_CYCLIC,
        )
        msg = BroadcastMessage.objects.create(name="come-back", text_en="Miss you")
        BroadcastCampaignMessage.objects.create(campaign=c, message=msg, position=0)
        run = BroadcastRun.objects.create(
            campaign=c,
            status=BroadcastRun.STATUS_COMPLETED,
            targeted_count=1,
            sent_count=1,
        )
        # Sent 1 day ago, still idle → too soon to remind
        BroadcastDelivery.objects.create(
            run=run,
            campaign=c,
            user=self.both_old,
            message=msg,
            status=BroadcastDelivery.STATUS_SENT,
            sent_at=self.now - timedelta(days=1),
        )
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertNotIn(self.both_old.id, ids)
        self.assertIn(self.never.id, ids)

        # Same idle streak, but last send older than 7d → remind again
        BroadcastDelivery.objects.filter(user=self.both_old, campaign=c).update(
            sent_at=self.now - timedelta(days=8)
        )
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertIn(self.both_old.id, ids)

    def test_once_per_inactivity_activity_reset_allows_sooner(self):
        """Came back after send, then idle 7d again → eligible even if last send was recent."""
        from apps.core.models import BroadcastDelivery, BroadcastRun

        c = BroadcastCampaign.objects.create(
            name="reengage-reset",
            audience_mode=BroadcastCampaign.AUDIENCE_ALL,
            inactive_only=True,
            inactive_unit=BroadcastCampaign.UNIT_DAYS,
            inactive_value=7,
            once_per_inactivity=True,
        )
        msg = BroadcastMessage.objects.create(name="reset-msg", text_en="Hi")
        run = BroadcastRun.objects.create(campaign=c, status=BroadcastRun.STATUS_COMPLETED)
        BroadcastDelivery.objects.create(
            run=run,
            campaign=c,
            user=self.both_old,
            message=msg,
            status=BroadcastDelivery.STATUS_SENT,
            sent_at=self.now - timedelta(days=20),
        )
        # Activity after that send, then idle >7d
        self.both_old.last_bot_interaction_at = self.now - timedelta(days=10)
        self.both_old.last_miniapp_at = self.now - timedelta(days=10)
        self.both_old.last_login = self.now - timedelta(days=10)
        self.both_old.save(
            update_fields=["last_bot_interaction_at", "last_miniapp_at", "last_login"]
        )
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertIn(self.both_old.id, ids)

    def test_once_per_inactivity_off_allows_repeat_while_still_idle(self):
        from apps.core.models import BroadcastDelivery, BroadcastRun

        c = BroadcastCampaign.objects.create(
            name="spam-idle",
            audience_mode=BroadcastCampaign.AUDIENCE_ALL,
            inactive_only=True,
            inactive_unit=BroadcastCampaign.UNIT_DAYS,
            inactive_value=7,
            once_per_inactivity=False,
        )
        msg = BroadcastMessage.objects.create(name="again", text_en="Hi again")
        run = BroadcastRun.objects.create(campaign=c, status=BroadcastRun.STATUS_COMPLETED)
        BroadcastDelivery.objects.create(
            run=run,
            campaign=c,
            user=self.both_old,
            message=msg,
            status=BroadcastDelivery.STATUS_SENT,
            sent_at=self.now - timedelta(days=1),
        )
        with patch("apps.core.broadcasts.timezone.now", return_value=self.now):
            ids = set(resolve_audience(c).values_list("id", flat=True))
        self.assertIn(self.both_old.id, ids)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class BroadcastScheduleTests(TestCase):
    def test_once_due_then_completed(self):
        c = BroadcastCampaign.objects.create(
            name="once",
            is_active=True,
            schedule_mode=BroadcastCampaign.SCHEDULE_ONCE,
            next_run_at=None,
        )
        self.assertTrue(campaign_is_due(c))
        finish_run_schedule(c)
        c.refresh_from_db()
        self.assertIsNotNone(c.once_completed_at)
        self.assertIsNone(c.next_run_at)
        self.assertFalse(c.is_active)
        self.assertFalse(campaign_is_due(c))

    def test_cyclic_sets_next_run(self):
        c = BroadcastCampaign.objects.create(
            name="cyclic",
            is_active=True,
            schedule_mode=BroadcastCampaign.SCHEDULE_CYCLIC,
            interval_unit=BroadcastCampaign.UNIT_HOURS,
            interval_value=6,
            next_run_at=timezone.now() - timedelta(minutes=1),
        )
        self.assertTrue(campaign_is_due(c))
        before = timezone.now()
        finish_run_schedule(c)
        c.refresh_from_db()
        self.assertIsNotNone(c.next_run_at)
        self.assertGreaterEqual(c.next_run_at, before + timedelta(hours=5, minutes=50))
        self.assertFalse(campaign_is_due(c))

    def test_inactive_campaign_not_due(self):
        c = BroadcastCampaign.objects.create(
            name="off",
            is_active=False,
            schedule_mode=BroadcastCampaign.SCHEDULE_ONCE,
        )
        self.assertFalse(campaign_is_due(c))


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class BroadcastSendTests(TestCase):
    def setUp(self):
        cache.clear()
        cfg = get_or_create_app_config()
        cfg.set_bot_token("123:TESTTOKEN")
        cfg.bot_enabled = True
        cfg.save()
        self.user = User.objects.create_user(
            username="tg_bc_send",
            telegram_id=920001,
            bot_blocked=True,
            bot_blocked_at=timezone.now(),
        )
        self.msg1 = BroadcastMessage.objects.create(name="m1", text_en="Hello <b>1</b>")
        self.msg2 = BroadcastMessage.objects.create(name="m2", text_en="Hello 2")
        self.campaign = BroadcastCampaign.objects.create(
            name="send-camp",
            is_active=True,
            audience_mode=BroadcastCampaign.AUDIENCE_SINGLE,
            schedule_mode=BroadcastCampaign.SCHEDULE_ONCE,
            min_gap_seconds=0,
            next_run_at=timezone.now() - timedelta(seconds=1),
        )
        self.campaign.audience_users.add(self.user)
        BroadcastCampaignMessage.objects.create(
            campaign=self.campaign, message=self.msg1, position=0
        )
        BroadcastCampaignMessage.objects.create(
            campaign=self.campaign, message=self.msg2, position=1
        )

    @patch("apps.core.broadcasts.send_broadcast_message")
    @patch("apps.core.tasks.process_broadcast_run")
    def test_start_and_process_sends_both_clears_bot_blocked(self, mock_task, mock_send):
        mock_send.return_value = {"message_id": 1}
        mock_task.apply_async = lambda *a, **k: None
        result = start_campaign_run(self.campaign.pk)
        self.assertTrue(result.get("ok"), result)
        run_id = result["run_id"]
        out = process_run(run_id)
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(out.get("sent"), 2)
        self.assertEqual(mock_send.call_count, 2)
        self.user.refresh_from_db()
        self.assertFalse(self.user.bot_blocked)
        self.assertIsNone(self.user.bot_blocked_at)
        run = BroadcastRun.objects.get(pk=run_id)
        self.assertEqual(run.status, BroadcastRun.STATUS_COMPLETED)
        self.assertEqual(
            BroadcastDelivery.objects.filter(run=run, status=BroadcastDelivery.STATUS_SENT).count(),
            2,
        )
        self.campaign.refresh_from_db()
        self.assertIsNotNone(self.campaign.once_completed_at)
        self.assertFalse(self.campaign.is_active)
        tick = tick_due_campaigns()
        self.assertEqual(tick["started"], 0)

    @patch("apps.core.broadcasts.send_broadcast_message")
    @patch("apps.core.tasks.process_broadcast_run")
    def test_bot_blocked_marks_flag_and_skips_remaining_messages(self, mock_task, mock_send):
        mock_task.apply_async = lambda *a, **k: None
        self.user.bot_blocked = False
        self.user.bot_blocked_at = None
        self.user.save(update_fields=["bot_blocked", "bot_blocked_at"])
        mock_send.side_effect = RuntimeError("Forbidden: bot was blocked by the user")
        result = start_campaign_run(self.campaign.pk, force=True)
        self.assertTrue(result.get("ok"))
        out = process_run(result["run_id"])
        self.assertTrue(out.get("ok"))
        self.assertEqual(out.get("failed"), 1)
        self.assertEqual(out.get("skipped"), 1)
        self.assertEqual(mock_send.call_count, 1)
        self.user.refresh_from_db()
        self.assertTrue(self.user.bot_blocked)
        skipped = BroadcastDelivery.objects.get(
            run_id=result["run_id"], status=BroadcastDelivery.STATUS_SKIPPED
        )
        self.assertEqual(skipped.error_code, "bot_blocked")

    def test_all_audience_excludes_bot_blocked(self):
        self.campaign.audience_mode = BroadcastCampaign.AUDIENCE_ALL
        self.campaign.save(update_fields=["audience_mode"])
        reachable = User.objects.create_user(username="tg_bc_ok", telegram_id=920002)
        ids = set(resolve_audience(self.campaign).values_list("pk", flat=True))
        self.assertIn(reachable.pk, ids)
        self.assertNotIn(self.user.pk, ids)

    @patch("apps.core.tasks.process_broadcast_run")
    def test_inactive_hard_blocks_start_even_with_force(self, mock_task):
        self.campaign.is_active = False
        self.campaign.save(update_fields=["is_active"])
        result = start_campaign_run(self.campaign.pk, force=True)
        self.assertFalse(result.get("ok"))
        self.assertEqual(result.get("reason"), "inactive")
        mock_task.apply_async.assert_not_called()

    @patch("apps.core.tasks.process_broadcast_run")
    def test_disabled_campaign_skipped_by_tick(self, mock_task):
        self.campaign.is_active = False
        self.campaign.save(update_fields=["is_active"])
        tick = tick_due_campaigns()
        self.assertEqual(tick["started"], 0)
        mock_task.apply_async.assert_not_called()

    @patch("apps.core.broadcasts.send_broadcast_message")
    @patch("apps.core.tasks.process_broadcast_run")
    def test_delivery_idempotent_unique_per_run(self, mock_task, mock_send):
        mock_task.apply_async = lambda *a, **k: None
        mock_send.return_value = {"message_id": 1}
        result = start_campaign_run(self.campaign.pk, force=True)
        run_id = result["run_id"]
        process_run(run_id)
        # Second process is no-op
        again = process_run(run_id)
        self.assertTrue(again.get("skipped") or again.get("ok"))
        self.assertEqual(mock_send.call_count, 2)
        self.assertEqual(
            BroadcastDelivery.objects.filter(run_id=run_id).count(),
            2,
        )


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class BroadcastMessageSystemKeyTests(TestCase):
    def test_many_campaign_messages_without_system_key(self):
        a = BroadcastMessage.objects.create(name="campaign-a", text_en="A")
        b = BroadcastMessage.objects.create(name="campaign-b", text_en="B")
        self.assertIsNone(a.system_key)
        self.assertIsNone(b.system_key)


class BroadcastMessageButtonTests(TestCase):
    def test_build_markup_open_starpay_localized(self):
        from apps.core.broadcast_send import build_message_reply_markup
        from apps.core.models import BroadcastMessageButton

        msg = BroadcastMessage.objects.create(name="with-btn", text_en="Hi")
        BroadcastMessageButton.objects.create(
            message=msg,
            preset=BroadcastMessageButton.PRESET_OPEN_STARPAY,
            label_ru="📱 Открыть StarPay",
            position=0,
        )
        BroadcastMessageButton.objects.create(
            message=msg,
            preset=BroadcastMessageButton.PRESET_OPEN_STARPAY,
            position=1,
            is_active=False,
        )
        with override_settings(WEBAPP_ENTRY_URL="https://example.com/en", PUBLIC_ORIGIN="https://example.com"):
            markup = build_message_reply_markup(msg, "ru")
        self.assertEqual(len(markup["inline_keyboard"]), 1)
        cell = markup["inline_keyboard"][0][0]
        self.assertEqual(cell["text"], "📱 Открыть StarPay")
        self.assertEqual(cell["web_app"]["url"], "https://example.com/shop")

    def test_webapp_page_urls_strip_entry_shop_suffix(self):
        from apps.core.broadcast_i18n import open_starpay_reply_markup, webapp_page_url

        entry = "https://market.jumabaev.com/shop"
        with override_settings(WEBAPP_ENTRY_URL=entry, PUBLIC_ORIGIN="https://market.jumabaev.com"):
            self.assertEqual(webapp_page_url("ru", "home"), f"{entry}")
            self.assertEqual(webapp_page_url("ru", "stars"), "https://market.jumabaev.com/stars")
            self.assertEqual(webapp_page_url("ru", "orders"), "https://market.jumabaev.com/orders/all")
            markup = open_starpay_reply_markup("ru", page_key="stars")
            self.assertEqual(
                markup["inline_keyboard"][0][0]["web_app"]["url"],
                "https://market.jumabaev.com/stars",
            )

    def test_no_buttons_means_no_markup(self):
        from apps.core.broadcast_send import build_message_reply_markup

        msg = BroadcastMessage.objects.create(name="plain", text_en="Hi")
        self.assertIsNone(build_message_reply_markup(msg, "en"))

    @patch("apps.core.broadcasts.send_broadcast_message")
    @patch("apps.core.tasks.process_broadcast_run")
    def test_send_passes_message_with_buttons(self, mock_task, mock_send):
        from apps.core.models import BroadcastMessageButton
        from apps.core.services import get_or_create_app_config

        cache.clear()
        cfg = get_or_create_app_config()
        cfg.set_bot_token("123:TESTTOKEN")
        cfg.save()
        mock_task.apply_async = lambda *a, **k: None
        mock_send.return_value = {"message_id": 1}

        user = User.objects.create_user(
            username="tg_bc_btn", telegram_id=930001, locale="uz"
        )
        msg = BroadcastMessage.objects.create(
            name="btn-msg",
            text_en="Open app",
            text_uz="Ilovani oching",
        )
        BroadcastMessageButton.objects.create(
            message=msg,
            preset=BroadcastMessageButton.PRESET_OPEN_STARPAY,
            position=0,
        )
        campaign = BroadcastCampaign.objects.create(
            name="btn-camp",
            is_active=True,
            audience_mode=BroadcastCampaign.AUDIENCE_SINGLE,
            schedule_mode=BroadcastCampaign.SCHEDULE_ONCE,
            min_gap_seconds=0,
        )
        campaign.audience_users.add(user)
        BroadcastCampaignMessage.objects.create(campaign=campaign, message=msg, position=0)

        result = start_campaign_run(campaign.pk, force=True)
        self.assertTrue(result.get("ok"), result)
        process_run(result["run_id"])
        self.assertEqual(mock_send.call_count, 1)
        kwargs = mock_send.call_args.kwargs
        self.assertEqual(kwargs["message"].pk, msg.pk)
        self.assertEqual(kwargs["locale"], "uz")

    def test_send_broadcast_message_sticker_only(self):
        from apps.core.broadcast_send import send_broadcast_message

        msg = BroadcastMessage.objects.create(
            name="sticker-msg",
            content_type=BroadcastMessage.CONTENT_STICKER,
            sticker_file_id="CAACAgIAAxkBAAStub",
            text_en="ignored",
        )
        with patch("apps.core.broadcast_send.send_broadcast_sticker") as mock_sticker:
            with patch("apps.core.broadcast_send.send_broadcast_text") as mock_text:
                mock_sticker.return_value = {"message_id": 9}
                send_broadcast_message(token="t", chat_id=1, message=msg, locale="ru")
        mock_sticker.assert_called_once()
        self.assertEqual(mock_sticker.call_args.kwargs["sticker_file_id"], "CAACAgIAAxkBAAStub")
        mock_text.assert_not_called()

    def test_send_broadcast_message_picks_locale_text(self):
        from apps.core.broadcast_send import send_broadcast_message

        msg = BroadcastMessage.objects.create(
            name="text-msg",
            content_type=BroadcastMessage.CONTENT_TEXT,
            text_en="Hello",
            text_ru="Привет",
            sticker_file_id="SHOULD_NOT_SEND",
        )
        with patch("apps.core.broadcast_send.send_broadcast_sticker") as mock_sticker:
            with patch("apps.core.broadcast_send.send_broadcast_text") as mock_text:
                mock_text.return_value = {"message_id": 9}
                send_broadcast_message(token="t", chat_id=1, message=msg, locale="ru")
        mock_text.assert_called_once()
        self.assertEqual(mock_text.call_args.kwargs["text"], "Привет")
        mock_sticker.assert_not_called()

    def test_flood_fails_once_no_auto_retry(self):
        from apps.core.broadcast_send import TelegramFloodError, send_broadcast_message

        msg = BroadcastMessage.objects.create(name="flood", text_en="Hi")
        with patch("apps.core.broadcast_send.send_broadcast_text") as mock_text:
            mock_text.side_effect = TelegramFloodError(1, "Too Many Requests: retry after 1")
            with self.assertRaises(TelegramFloodError):
                send_broadcast_message(token="t", chat_id=1, message=msg, locale="en")
        self.assertEqual(mock_text.call_count, 1)

    def test_new_button_form_with_defaults_is_considered_changed(self):
        """Regression: Django drops new inlines when every field equals its default."""
        from apps.core.admin_broadcasts import BroadcastMessageButtonAdminForm
        from apps.core.models import BroadcastMessageButton

        form = BroadcastMessageButtonAdminForm(
            data={
                "buttons-0-preset": BroadcastMessageButton.PRESET_OPEN_STARPAY,
                "buttons-0-label_en": "",
                "buttons-0-label_ru": "",
                "buttons-0-label_uz": "",
                "buttons-0-is_active": "on",
            },
            prefix="buttons-0",
        )
        self.assertTrue(form.is_bound)
        self.assertTrue(form.has_changed())
        self.assertTrue(form.is_valid(), form.errors)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class BroadcastRetryTests(TestCase):
    def setUp(self):
        cache.clear()
        cfg = get_or_create_app_config()
        cfg.set_bot_token("123:TESTTOKEN")
        cfg.save()
        self.user = User.objects.create_user(username="tg_bc_retry", telegram_id=930001)
        self.msg = BroadcastMessage.objects.create(name="retry-msg", text_en="Retry me")
        self.campaign = BroadcastCampaign.objects.create(
            name="retry-campaign",
            audience_mode=BroadcastCampaign.AUDIENCE_SINGLE,
            is_active=True,
        )
        self.campaign.audience_users.add(self.user)
        BroadcastCampaignMessage.objects.create(
            campaign=self.campaign, message=self.msg, position=0
        )
        self.run = BroadcastRun.objects.create(
            campaign=self.campaign,
            status=BroadcastRun.STATUS_COMPLETED,
            targeted_count=1,
            sent_count=0,
            failed_count=1,
            skipped_count=0,
        )
        self.delivery = BroadcastDelivery.objects.create(
            run=self.run,
            campaign=self.campaign,
            user=self.user,
            message=self.msg,
            status=BroadcastDelivery.STATUS_FAILED,
            error_code="send_failed",
            error_detail="boom",
        )

    @patch("apps.core.broadcasts.send_broadcast_message")
    def test_retry_delivery_success_updates_counters(self, mock_send):
        from apps.core.broadcasts import retry_delivery

        mock_send.return_value = {"message_id": 1}
        result = retry_delivery(self.delivery.pk)
        self.assertTrue(result["ok"])
        self.delivery.refresh_from_db()
        self.run.refresh_from_db()
        self.assertEqual(self.delivery.status, BroadcastDelivery.STATUS_SENT)
        self.assertEqual(self.delivery.error_code, "")
        self.assertEqual(self.run.failed_count, 0)
        self.assertEqual(self.run.sent_count, 1)
        mock_send.assert_called_once()

    @patch("apps.core.broadcasts.send_broadcast_message")
    def test_retry_delivery_fails_once(self, mock_send):
        from apps.core.broadcasts import retry_delivery

        mock_send.side_effect = RuntimeError("still broken")
        result = retry_delivery(self.delivery.pk)
        self.assertFalse(result["ok"])
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, BroadcastDelivery.STATUS_FAILED)
        self.assertIn("still broken", self.delivery.error_detail)
        mock_send.assert_called_once()
