import json
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.core.domain_events import OPS_CUSTOMER_CHANGED, OPS_ORDER_CHANGED
from apps.core.event_bus import (
    ops_events_channel,
    publish_ops_customer_changed,
    publish_ops_order_changed,
    user_events_channel,
)


class OpsEventBusTests(SimpleTestCase):
    def test_ops_channel_name(self):
        self.assertEqual(ops_events_channel(), "starpay:events:ops")

    @patch("apps.core.event_bus.get_redis")
    def test_publish_order_writes_ops_channel_not_user(self, get_redis):
        client = MagicMock()
        get_redis.return_value = client

        publish_ops_order_changed("ord-1", "paid")

        client.publish.assert_called_once()
        channel, payload = client.publish.call_args[0]
        self.assertEqual(channel, "starpay:events:ops")
        self.assertNotEqual(channel, user_events_channel(1))
        wire = json.loads(payload)
        self.assertEqual(wire["event"], OPS_ORDER_CHANGED)
        self.assertEqual(wire["data"]["order_id"], "ord-1")
        self.assertEqual(wire["data"]["status"], "paid")
        self.assertTrue(wire["created_at"])

    @patch("apps.core.event_bus.get_redis")
    def test_publish_customer_writes_ops_channel(self, get_redis):
        client = MagicMock()
        get_redis.return_value = client

        publish_ops_customer_changed(42)

        channel, payload = client.publish.call_args[0]
        self.assertEqual(channel, ops_events_channel())
        wire = json.loads(payload)
        self.assertEqual(wire["event"], OPS_CUSTOMER_CHANGED)
        self.assertEqual(wire["data"]["customer_id"], 42)

    @patch("apps.core.event_bus.get_redis", side_effect=RuntimeError("redis down"))
    def test_publish_never_raises(self, _get_redis):
        publish_ops_order_changed("ord-2", "cancelled")
        publish_ops_customer_changed(7)
