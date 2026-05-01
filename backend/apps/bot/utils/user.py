
from asgiref.sync import sync_to_async
from apps.users.models import User

@sync_to_async
def _check_admin(user_id: int) -> bool:
    return User.objects.filter(telegram_id=user_id, is_staff=True).exists()

async def is_admin(user_id: int) -> bool:
    return await _check_admin(user_id)