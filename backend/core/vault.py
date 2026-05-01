import base64
import os
import platform
import uuid
import logging
from typing import Optional
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)

class VaultError(Exception):
    pass

class VaultLockedError(VaultError):
    """Legacy exception for backward compatibility."""
    pass

class HardwareBinder:
    @staticmethod
    def get_id() -> str:
        """Retrieve a unique hardware ID, persisted in the vault directory."""
        # 1. Environment override
        forced_hwid = os.getenv("FORCED_HWID")
        if forced_hwid:
            return forced_hwid

        # 2. Try to read persistent ID from vault directory
        vault_path = getattr(settings, 'VAULT_STORE_PATH', '/vault/vault.json')
        vault_dir = os.path.dirname(vault_path)
        device_id_path = os.path.join(vault_dir, 'device.id')
        
        if os.path.exists(device_id_path):
            try:
                with open(device_id_path, 'r') as f:
                    return f.read().strip()
            except Exception:
                pass

        # 3. Generate a new one if missing
        # We combine hostname + MAC-derived ID for the initial seed
        new_id = f"{platform.node()}-{uuid.getnode()}"
        
        # Save it to the vault directory for persistence across container restarts
        if os.path.exists(vault_dir):
            try:
                with open(device_id_path, 'w') as f:
                    f.write(new_id)
            except Exception:
                pass
                
        return new_id

class AdvancedVault:
    """
    Automated Vault using KEK/DEK hierarchy:
    1. core/secret.key + HWID -> Argon2 -> KEK
    2. KEK decrypts ENCRYPTED_DEK (from .env) -> DEK
    3. DEK performs AES-256-GCM on fields
    """
    
    PREFIX = "v2:"
    
    def __init__(self):
        self._dek: Optional[bytes] = None
        self._last_unlock_error: Optional[str] = None
        # Isolated paths from settings
        self._master_secret_path = getattr(settings, 'VAULT_SECRET_PATH')
        self._encrypted_dek_path = getattr(settings, 'VAULT_STORE_PATH')
        
    def _get_master_secret(self) -> bytes:
        if not os.path.exists(self._master_secret_path):
            # Development fallback if file doesn't exist
            dev_secret = os.getenv("DEV_VAULT_SECRET")
            if dev_secret:
                return dev_secret.encode()
            raise VaultError(_("Master secret file not found at %s. Please run initvault.") % self._master_secret_path)
            
        try:
            with open(self._master_secret_path, 'rb') as f:
                return f.read().strip()
        except PermissionError:
            raise VaultError(_("Permission denied reading %s. Ensure correct file rights.") % self._master_secret_path)

    def _derive_kek(self) -> bytes:
        master_secret = self._get_master_secret()
        hwid = HardwareBinder.get_id()
        
        # Combine secret and hardware binding
        combined_input = master_secret + hwid.encode()
        
        # We use Argon2 to derive a fixed-length KEK from the variable input.
        salt = settings.ENCRYPTED_FIELD_KEY.encode()[:16] # Argon2 ideally wants 16 bytes
        if len(salt) < 16:
            salt = salt.ljust(16, b'0')
            
        from argon2.low_level import hash_secret_raw, Type
        
        kek = hash_secret_raw(
            secret=combined_input,
            salt=salt,
            time_cost=2,
            memory_cost=65536, # 64MB
            parallelism=2,
            hash_len=32,
            type=Type.ID
        )
        return kek

    def get_dek(self) -> bytes:
        if self._dek:
            return self._dek
            
        # 1. Try vault.json file first (new standard for volume persistence)
        if os.path.exists(self._encrypted_dek_path):
            try:
                import json
                with open(self._encrypted_dek_path, 'r') as f:
                    data = json.load(f)
                    encrypted_dek_b64 = data.get("encrypted_dek")
            except Exception as e:
                logger.warning(f"Failed to read vault.json: {e}")

        # 2. Fallback to environment variable (legacy support)
        if not encrypted_dek_b64:
            encrypted_dek_b64 = os.getenv("ENCRYPTED_DEK")

        if not encrypted_dek_b64:
            raise VaultError(_("Encrypted DEK not found (checked %s and ENV). Please run initvault.") % self._encrypted_dek_path)
            
        try:
            kek = self._derive_kek()
            encrypted_dek = base64.b64decode(encrypted_dek_b64)
            
            # Decrypt the DEK using the KEK (AES-GCM)
            aesgcm = AESGCM(kek)
            nonce = encrypted_dek[:12]
            ciphertext = encrypted_dek[12:]
            self._dek = aesgcm.decrypt(nonce, ciphertext, None)
            return self._dek
        except Exception as e:
            err_msg = str(e) or "Cryptography Error"
            # Avoid log spam: only log once per unique error
            if self._last_unlock_error != err_msg:
                logger.error(f"Vault Unlock Failed: {err_msg}")
                self._last_unlock_error = err_msg
            raise VaultError(_("Vault unlock failed. Hardware binding or Master Secret mismatch."))

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return plaintext
            
        dek = self.get_dek()
        aesgcm = AESGCM(dek)
        nonce = os.urandom(12)
        ciphertext = aesgcm.encrypt(nonce, plaintext.encode(), None)
        
        # Result: prefix + b64(nonce + ciphertext)
        # AESGCM.encrypt returns ciphertext + tag (16 bytes) appended
        combined = nonce + ciphertext
        return self.PREFIX + base64.b64encode(combined).decode('utf-8')

    def decrypt(self, encrypted_text: str) -> str:
        if not encrypted_text:
            return encrypted_text
            
        if not encrypted_text.startswith(self.PREFIX):
            # Attempt legacy decryption if it looks like Fernet (starts with gAAAAA)
            if encrypted_text.startswith("gAAAAA"):
                return self._decrypt_legacy(encrypted_text)
            return encrypted_text
            
        try:
            dek = self.get_dek()
            aesgcm = AESGCM(dek)
            
            # Remove prefix and decode b64
            data = base64.b64decode(encrypted_text[len(self.PREFIX):])
            nonce = data[:12]
            ciphertext = data[12:]
            
            decrypted = aesgcm.decrypt(nonce, ciphertext, None)
            return decrypted.decode('utf-8')
        except Exception:
            # If decryption fails, return placeholder to avoid 500s
            return "🔒 Decryption Failed"

    def _decrypt_legacy(self, encrypted_text: str) -> str:
        # We need to keep a way to read old data during migration.
        # This uses the OLD PBKDF2 + Fernet logic.
        from cryptography.fernet import Fernet
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
        from cryptography.hazmat.primitives import hashes
        
        # User MUST provide the old password in an env var for migration
        old_password = os.getenv("LEGACY_VAULT_PASSWORD")
        if not old_password:
            return "🔒 Legacy Lock (Set LEGACY_VAULT_PASSWORD)"
            
        try:
            # Old derivation logic
            server_secret = settings.ENCRYPTED_FIELD_KEY.encode()
            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=server_secret,
                iterations=480000,
            )
            key = base64.urlsafe_b64encode(kdf.derive(old_password.encode()))
            fernet = Fernet(key)
            return fernet.decrypt(encrypted_text.encode()).decode('utf-8')
        except Exception:
            return "🔒 Legacy Decryption Failed"

    def is_unlocked(self):
        try:
            return self.get_dek() is not None
        except Exception:
            return False

vault = AdvancedVault()
