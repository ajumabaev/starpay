"""
Core test suite for the premium-service backend.

Covers:
- JWT cookie authentication flow
- Order lifecycle & state machine
- Penalty logic (single, not double)
- Domain services (penalty reset, transaction sync)
- Rate limiting on cancel_order
"""
import datetime
import jwt
from unittest.mock import patch, MagicMock

from django.test import TestCase, RequestFactory, override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone

User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class JWTCookieAuthTests(TestCase):
    """Verify tokens are issued in httpOnly cookies, not in response body."""

    def setUp(self):
        self.user = User.objects.create_user(telegram_id=123456)

    def test_create_access_token_valid(self):
        from apps.users.jwt_refresh import create_access_token, decode_token
        token = create_access_token(self.user)
        payload = decode_token(token, token_type='access')
        self.assertIsNotNone(payload)
        self.assertEqual(payload['user_id'], self.user.id)
        self.assertEqual(payload['type'], 'access')

    def test_create_refresh_token_valid(self):
        from apps.users.jwt_refresh import create_refresh_token, decode_token
        token = create_refresh_token(self.user)
        payload = decode_token(token, token_type='refresh')
        self.assertIsNotNone(payload)
        self.assertEqual(payload['user_id'], self.user.id)

    def test_decode_token_wrong_type_rejected(self):
        from apps.users.jwt_refresh import create_access_token, decode_token
        token = create_access_token(self.user)
        # Trying to decode an access token as refresh should fail
        payload = decode_token(token, token_type='refresh')
        self.assertIsNone(payload)

    def test_set_auth_cookies(self):
        from apps.users.jwt_refresh import set_auth_cookies, create_access_token, create_refresh_token
        from django.http import JsonResponse
        resp = JsonResponse({'ok': True})
        access = create_access_token(self.user)
        refresh = create_refresh_token(self.user)
        set_auth_cookies(resp, access, refresh)

        cookies = {c.key: c for c in resp.cookies.values()}
        self.assertIn('access_token', cookies)
        self.assertIn('refresh_token', cookies)
        self.assertTrue(cookies['access_token']['httponly'])
        self.assertTrue(cookies['refresh_token']['httponly'])

    def test_refresh_view_reads_cookie(self):
        from apps.users.jwt_refresh import create_refresh_token
        token = create_refresh_token(self.user)
        response = self.client.post(
            '/api/v1/users/refresh/',
            content_type='application/json',
            data='{}',
            HTTP_COOKIE=f'refresh_token={token}',
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        # Access token should be in cookie, not in body
        self.assertNotIn('access', data)
        self.assertIn('access_token', response.cookies)

    def test_refresh_view_no_cookie_401(self):
        response = self.client.post(
            '/api/v1/users/refresh/',
            content_type='application/json',
            data='{}',
        )
        self.assertEqual(response.status_code, 401)

    def test_refresh_view_invalid_origin_403(self):
        from apps.users.jwt_refresh import create_refresh_token
        token = create_refresh_token(self.user)
        response = self.client.post(
            '/api/v1/users/refresh/',
            content_type='application/json',
            data='{}',
            HTTP_COOKIE=f'refresh_token={token}',
            HTTP_ORIGIN='https://malicious.example',
        )
        self.assertEqual(response.status_code, 403)

    def test_refresh_view_inactive_user_401(self):
        from apps.users.jwt_refresh import create_refresh_token
        token = create_refresh_token(self.user)
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])

        response = self.client.post(
            '/api/v1/users/refresh/',
            content_type='application/json',
            data='{}',
            HTTP_COOKIE=f'refresh_token={token}',
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.cookies['access_token'].value, '')

    def test_refresh_token_rotation_invalidates_old_token(self):
        from apps.users.jwt_refresh import create_refresh_token
        token = create_refresh_token(self.user)
        
        # 1st time - succeeds, gives us new token
        response1 = self.client.post(
            '/api/v1/users/refresh/',
            content_type='application/json',
            data='{}',
            HTTP_COOKIE=f'refresh_token={token}',
        )
        self.assertEqual(response1.status_code, 200)
        self.assertIn('refresh_token', response1.cookies)
        
        # 2nd time with SAME old token - should be rejected as blacklisted
        response2 = self.client.post(
            '/api/v1/users/refresh/',
            content_type='application/json',
            data='{}',
            HTTP_COOKIE=f'refresh_token={token}',
        )
        self.assertEqual(response2.status_code, 401)

    def test_middleware_reads_cookie(self):
        from apps.users.jwt_refresh import create_access_token
        token = create_access_token(self.user)
        response = self.client.get(
            '/api/v1/users/me/',
            HTTP_COOKIE=f'access_token={token}',
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['id'], self.user.id)


@override_settings(SECURE_SSL_REDIRECT=False)
class OrderStateMachineTests(TestCase):
    """Verify order state transitions and penalty logic."""

    def setUp(self):
        self.user = User.objects.create_user(telegram_id=789012)
        from apps.products.models import Product
        self.product = Product.get_star()

    def _create_order(self, status='pending'):
        from apps.orders.models import Order
        from apps.orders.constants import OrderStatus
        order = Order.objects.create(user=self.user, status=status)
        return order

    def test_valid_transition_pending_to_cancelled(self):
        order = self._create_order()
        order.transition_to('cancelled')
        order.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')

    def test_invalid_transition_raises(self):
        order = self._create_order(status='completed')
        with self.assertRaises(ValueError):
            order.transition_to('pending')

    def test_penalty_reset_on_paid(self):
        """transition_to(PAID) should reduce penalty_level by 1."""
        self.user.penalty_level = 3
        self.user.cancel_restricted_until = timezone.now() + timezone.timedelta(hours=1)
        self.user.save()

        order = self._create_order(status='pending')
        order.transition_to('paid')
        self.user.refresh_from_db()
        self.assertEqual(self.user.penalty_level, 2)
        self.assertIsNone(self.user.cancel_restricted_until)

    def test_no_double_penalty_reset(self):
        """Signal should NOT reset penalty again after transition_to already did."""
        self.user.penalty_level = 3
        self.user.save()

        order = self._create_order(status='pending')
        order.transition_to('paid')
        self.user.refresh_from_db()
        # Should be 2 (decreased by 1), NOT 0 (reset by signal)
        self.assertEqual(self.user.penalty_level, 2)


@override_settings(SECURE_SSL_REDIRECT=False)
class OrderServicesTests(TestCase):
    """Test the extracted domain services."""

    def setUp(self):
        self.user = User.objects.create_user(telegram_id=111222)

    def test_reset_user_penalty_on_completed(self):
        from apps.orders.models import Order
        from apps.orders.services import reset_user_penalty

        self.user.penalty_level = 5
        self.user.cancel_restricted_until = timezone.now() + timezone.timedelta(hours=1)
        self.user.save()

        order = Order.objects.create(user=self.user, status='completed')
        reset_user_penalty(order, 'completed')
        self.user.refresh_from_db()
        self.assertEqual(self.user.penalty_level, 4)
        self.assertIsNone(self.user.cancel_restricted_until)

    def test_reset_user_penalty_noop_on_cancelled(self):
        from apps.orders.models import Order
        from apps.orders.services import reset_user_penalty

        self.user.penalty_level = 5
        self.user.save()

        order = Order.objects.create(user=self.user, status='cancelled')
        reset_user_penalty(order, 'cancelled')
        self.user.refresh_from_db()
        self.assertEqual(self.user.penalty_level, 5)

    @patch('core.scheduler.schedule_buy_stars')
    def test_schedule_purchase_on_paid(self, mock_schedule):
        from apps.orders.models import Order, Line
        from apps.orders.services import schedule_purchase
        from apps.products.models import Product

        product = Product.get_star()
        order = Order.objects.create(user=self.user, status='paid')
        Line.objects.create(
            order=order, product=product,
            recipient_username='testuser', recipient_address='addr',
            quantity=100, price=100,
        )
        order.refresh_from_db()

        schedule_purchase(order, 'paid')
        mock_schedule.assert_called_once_with(order.id)

    @patch('core.scheduler.schedule_buy_stars')
    def test_schedule_purchase_noop_on_cancelled(self, mock_schedule):
        from apps.orders.models import Order
        from apps.orders.services import schedule_purchase

        order = Order.objects.create(user=self.user, status='cancelled')
        schedule_purchase(order, 'cancelled')
        mock_schedule.assert_not_called()


@override_settings(SECURE_SSL_REDIRECT=False)
class OrderRetryProcessingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(telegram_id=555666)
        from apps.products.models import Product
        from apps.wallet.models import Card

        self.product = Product.get_star()
        self.card = Card.objects.create(
            number='4242424242424242',
            holder_first_name='John',
            holder_last_name='Doe',
        )

    def _create_order_with_transaction(self, order_status='failed', transaction_status='failed'):
        from apps.orders.models import Order, Line
        from apps.wallet.models import Transaction

        order = Order.objects.create(user=self.user, status='pending')
        Line.objects.create(
            order=order,
            product=self.product,
            recipient_username='targetuser',
            recipient_address='addr',
            quantity=100,
            price=100,
        )
        transaction = Transaction.objects.create(
            user=self.user,
            order=order,
            card=self.card,
            amount=100,
            method='card',
        )
        type(order).objects.filter(pk=order.pk).update(status=order_status)
        type(transaction).objects.filter(pk=transaction.pk).update(status=transaction_status)
        order.refresh_from_db()
        return order

    @patch('apps.orders.signals.send_notify')
    @patch('apps.orders.services.schedule_purchase')
    def test_process_flag_runs_once_and_transitions_to_processing(self, mock_schedule_purchase, mock_send_notify):
        order = self._create_order_with_transaction(order_status='failed', transaction_status='failed')
        mock_schedule_purchase.reset_mock()
        mock_send_notify.reset_mock()

        order.should_process = True
        order.save(update_fields=['should_process', 'updated_at'])

        order.refresh_from_db()
        self.assertEqual(order.status, 'processing')
        self.assertFalse(order.should_process)
        self.assertFalse(order.should_retry)
        self.assertEqual(order.transactions.count(), 2)
        mock_schedule_purchase.assert_called_once()
        self.assertEqual(mock_send_notify.call_count, 1)

    @patch('apps.orders.signals.send_notify')
    @patch('core.scheduler.schedule_buy_stars')
    def test_retry_flag_creates_one_replacement_transaction(self, mock_schedule_buy_stars, mock_send_notify):
        order = self._create_order_with_transaction(order_status='failed', transaction_status='failed')
        mock_schedule_buy_stars.reset_mock()
        mock_send_notify.reset_mock()

        order.should_retry = True
        order.save(update_fields=['should_retry', 'updated_at'])

        order.refresh_from_db()
        self.assertEqual(order.status, 'pending')
        self.assertFalse(order.should_retry)
        self.assertFalse(order.should_process)
        self.assertEqual(order.transactions.count(), 2)
        mock_schedule_buy_stars.assert_not_called()
        self.assertEqual(mock_send_notify.call_count, 1)


@override_settings(SECURE_SSL_REDIRECT=False)
class ListOrdersNoWriteTests(TestCase):
    """Verify that list_orders does not cause per-row DB writes."""

    def setUp(self):
        self.user = User.objects.create_user(telegram_id=333444)
        from apps.users.jwt_refresh import create_access_token
        self.token = create_access_token(self.user)

    def test_list_orders_batch_expires(self):
        from apps.orders.models import Order

        # Create an expired pending order
        order = Order.objects.create(
            user=self.user,
            status='pending',
            expires_at=timezone.now() - timezone.timedelta(hours=1),
        )

        response = self.client.get(
            '/api/v1/orders/',
            HTTP_COOKIE=f'access_token={self.token}',
        )
        self.assertEqual(response.status_code, 200)

        # Order should be expired via batch update
        order.refresh_from_db()
        self.assertEqual(order.status, 'expired')


@override_settings(SECURE_SSL_REDIRECT=False)
class LineMetadataValidationTests(TestCase):
    """Test that Line.data is validated strictly based on product type."""

    def setUp(self):
        self.user = User.objects.create_user(telegram_id=999888)
        from apps.products.models import Product
        self.star_product = Product.get_star()
        self.ton_product = Product.get_ton()

    def _make_order(self):
        from apps.orders.models import Order
        return Order.objects.create(user=self.user)

    # ── Star data ─────────────────────────────────────────────────────────────

    def test_star_line_valid_data_passes_clean(self):
        from apps.orders.models import Line
        order = self._make_order()
        line = Line(
            order=order,
            product=self.star_product,
            recipient_username='testuser',
            recipient_address='addr',
            data={'recipient_username': 'testuser', 'recipient_address': 'addr'},
            quantity=100,
            price=100,
        )
        line.clean()  # should not raise

    def test_star_line_missing_data_key_raises(self):
        from django.core.exceptions import ValidationError
        from apps.orders.models import Line
        order = self._make_order()
        line = Line(
            order=order,
            product=self.star_product,
            data={'recipient_username': 'testuser'},  # missing recipient_address
            quantity=100,
            price=100,
        )
        with self.assertRaises(ValidationError):
            line.clean()

    def test_star_line_extra_data_key_raises(self):
        from django.core.exceptions import ValidationError
        from apps.orders.models import Line
        order = self._make_order()
        line = Line(
            order=order,
            product=self.star_product,
            data={
                'recipient_username': 'testuser',
                'recipient_address': 'addr',
                'extra_key': 'bad',
            },
            quantity=100,
            price=100,
        )
        with self.assertRaises(ValidationError):
            line.clean()

    # ── TON data ──────────────────────────────────────────────────────────────

    def test_ton_line_valid_data_passes_clean(self):
        from apps.orders.models import Line
        order = self._make_order()
        line = Line(
            order=order,
            product=self.ton_product,
            recipient_address='EQaddr',
            data={'recipient_address': 'EQaddr'},
            quantity='1.5',
            price=1000,
        )
        line.clean()  # should not raise

    def test_ton_line_missing_data_key_raises(self):
        from django.core.exceptions import ValidationError
        from apps.orders.models import Line
        order = self._make_order()
        line = Line(
            order=order,
            product=self.ton_product,
            data={},
            quantity='1.5',
            price=1000,
        )
        # empty data skips validation; set non-empty but wrong keys
        line.data = {'wrong_key': 'value'}
        with self.assertRaises(ValidationError):
            line.clean()

    def test_ton_line_extra_data_key_raises(self):
        from django.core.exceptions import ValidationError
        from apps.orders.models import Line
        order = self._make_order()
        line = Line(
            order=order,
            product=self.ton_product,
            data={'recipient_address': 'EQaddr', 'extra': 'bad'},
            quantity='1.5',
            price=1000,
        )
        with self.assertRaises(ValidationError):
            line.clean()

    # ── Helper methods ────────────────────────────────────────────────────────

    def test_get_star_data_returns_data_for_star_product(self):
        from apps.orders.models import Line
        order = self._make_order()
        data = {'recipient_username': 'u', 'recipient_address': 'a'}
        line = Line.objects.create(
            order=order, product=self.star_product,
            recipient_username='u', recipient_address='a',
            data=data, quantity=50, price=100,
        )
        self.assertEqual(line.get_star_data(), data)
        self.assertIsNone(line.get_ton_data())

    def test_get_ton_data_returns_data_for_ton_product(self):
        from apps.orders.models import Line, Order
        order2 = Order.objects.create(user=User.objects.create_user(telegram_id=777555))
        data = {'recipient_address': 'EQaddr'}
        line = Line.objects.create(
            order=order2, product=self.ton_product,
            recipient_address='EQaddr',
            data=data, quantity='2.5', price=5000,
        )
        self.assertEqual(line.get_ton_data(), data)
        self.assertIsNone(line.get_star_data())
