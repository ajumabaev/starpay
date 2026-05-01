import json
import logging
from channels.generic.websocket import AsyncJsonWebsocketConsumer

class NotifyConsumer(AsyncJsonWebsocketConsumer):
    """Pushes notifications to the authenticated user's browser."""

    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4001)
            return

        self.group_name = f"user_{user.id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        group_name = getattr(self, "group_name", None)
        if group_name:
            await self.channel_layer.group_discard(group_name, self.channel_name)

    # Called by channel layer for notifications
    async def notify(self, event):
        def convert_datetimes(obj):
            if isinstance(obj, dict):
                return {k: convert_datetimes(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [convert_datetimes(i) for i in obj]
            elif hasattr(obj, 'isoformat') and callable(obj.isoformat):
                # Handles datetime, date, time
                return obj.isoformat()
            return obj

        payload = convert_datetimes(event["payload"])
        await self.send_json(payload)