import datetime
import jwt
from django.conf import settings
from django.contrib.auth import get_user_model

User = get_user_model()

JWT_SECRET = settings.JWT_SECRET
JWT_ALGORITHM = 'HS256'
JWT_EXP_DELTA_SECONDS = 7 * 24 * 60 * 60  # 7 days

def create_jwt_for_user(user):
    payload = {
        'user_id': user.id,
        'telegram_id': user.telegram_id,
        'exp': datetime.datetime.utcnow() + datetime.timedelta(seconds=JWT_EXP_DELTA_SECONDS),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token

def decode_jwt(token):
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user = User.objects.get(id=payload['user_id'])
        return user
    except Exception:
        return None
