import os
import secrets
import base64
from django.core.management.base import BaseCommand
from django.conf import settings
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from core.vault import vault, HardwareBinder

class Command(BaseCommand):
    help = "Initializes the Advanced Automated Vault (generates master secret and encrypted DEK)"

    def add_arguments(self, parser):
        parser.add_argument('--path', type=str, help='Path to master secret file')
        parser.add_argument('--force', action='store_true', help='Overwrite existing keys')

    def handle(self, *args, **options):
        secret_path = vault._master_secret_path
        vault_json_path = vault._encrypted_dek_path
        
        # 1. Existence and Health check
        if os.path.exists(secret_path) and os.path.exists(vault_json_path):
            try:
                # Test if we can actually unlock the vault
                vault.get_dek()
                if not options['force']:
                    self.stdout.write(self.style.SUCCESS("Vault is initialized and functional. Skipping."))
                    return
            except Exception as e:
                self.stderr.write(self.style.WARNING(f"Vault files exist but UNLOCK FAILED: {e}"))
                if not options['force']:
                    self.stderr.write(self.style.NOTICE("If you just updated the server hardware or container, you may need to run with --force."))
                    self.stderr.write(self.style.NOTICE("WARNING: Running with --force will generate a NEW key. Existing encrypted database fields will become UNREADABLE."))
                    return

        # 2. Setup Master Secret
        if not os.path.exists(secret_path) or options['force']:
            try:
                os.makedirs(os.path.dirname(secret_path), exist_ok=True)
                master_secret = secrets.token_bytes(32)
                with open(secret_path, 'wb') as f:
                    f.write(master_secret)
                self.stdout.write(self.style.SUCCESS(f"Generated new master secret at {secret_path}"))
            except Exception as e:
                self.stderr.write(self.style.ERROR(f"Failed to create secret file: {e}"))
                return

        # 3. Generate and Encrypt DEK
        dek = secrets.token_bytes(32)
        kek = vault._derive_kek()
        
        aesgcm = AESGCM(kek)
        nonce = secrets.token_bytes(12)
        encrypted_dek = aesgcm.encrypt(nonce, dek, None)
        encrypted_dek_b64 = base64.b64encode(nonce + encrypted_dek).decode('utf-8')
        
        # 4. Save to vault.json
        import json
        with open(vault_json_path, 'w') as f:
            json.dump({"encrypted_dek": encrypted_dek_b64}, f)
        
        self.stdout.write(self.style.SUCCESS(f"Generated and saved encrypted DEK to {vault_json_path}"))
        self.stdout.write(self.style.SUCCESS("VAULT INITIALIZATION COMPLETE"))
