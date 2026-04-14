from django.db import models
from cryptography.fernet import Fernet
import json
from django.core.exceptions import ValidationError
from django.conf import settings

from core.vault import vault

class EncryptedCharField(models.CharField):
    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        return name, path, args, kwargs
    
    def from_db_value(self, value, expression, connection):
        if value is None:
            return value
        if isinstance(value, bytes):
            value = value.decode('utf-8')
        
        try:
            decrypted = vault.decrypt(value)
            if decrypted.startswith(vault.PREFIX) or "🔒" in decrypted:
                from django.utils.translation import gettext_lazy as _
                return _("🔒 Locked")
            return decrypted
        except Exception:
            from django.utils.translation import gettext_lazy as _
            return _("🔒 Error")
    
    def to_python(self, value):
        if value is None:
            return value
        if isinstance(value, bytes):
            value = value.decode('utf-8')
        if isinstance(value, str):
            return value
        return str(value)
    
    def get_prep_value(self, value):
        if value is None:
            return value
        value = self.to_python(value)
        return vault.encrypt(value)


class EncryptedJSONField(models.JSONField):
    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        return name, path, args, kwargs
    
    def from_db_value(self, value, expression, connection):
        if value is None:
            return value
        if isinstance(value, bytes):
            value = value.decode('utf-8')
        
        try:
            decrypted = vault.decrypt(value)
            if decrypted.startswith(vault.PREFIX) or decrypted.startswith("🔒"):
                return {"_vault_status": decrypted if decrypted.startswith("🔒") else "🔒 Locked"}
            return json.loads(decrypted)
        except Exception:
            return {"_vault_status": "🔒 Decryption Failed"}
    
    def to_python(self, value):
        if value is None:
            return value
        if isinstance(value, bytes):
            value = value.decode('utf-8')
        if isinstance(value, (dict, list)):
            return value
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    
    def get_prep_value(self, value):
        if value is None:
            return value
        json_str = json.dumps(value)
        return vault.encrypt(json_str)
