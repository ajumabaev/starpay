import os
import getpass
from django.core.management.base import BaseCommand
from core.vault import vault, VaultError

from apps.wallet.models import Wallet, Card
from apps.automation.models import TelegramAccount, FragmentAccount

class Command(BaseCommand):
    help = "Migrates or re-encrypts all database records. Supports transition from legacy Fernet to Advanced AES-GCM."

    def add_arguments(self, parser):
        parser.add_argument('--legacy', action='store_true', help='Migrate from legacy Fernet vault')

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("=== VAULT DATA MIGRATOR ==="))
        
        # 1. Check if new vault is working
        try:
            vault.get_dek()
            self.stdout.write(self.style.SUCCESS("✅ Automated Vault is unlocked and active."))
        except VaultError as e:
            self.stdout.write(self.style.ERROR(f"❌ Automated Vault is locked: {e}"))
            self.stdout.write("Please run 'initvault' first and ensure your .env is correctly configured.")
            return

        # 2. Setup Legacy support if requested
        if options['legacy']:
            old_password = getpass.getpass(prompt='\nEnter your OLD Legacy Vault Password: ')
            os.environ["LEGACY_VAULT_PASSWORD"] = old_password
            self.stdout.write("Legacy password loaded for migration...")

        # Count records
        wallets = list(Wallet.objects.all())
        cards = list(Card.objects.all())
        tg_accounts = list(TelegramAccount.objects.all())
        frag_accounts = list(FragmentAccount.objects.all())
        
        total = len(wallets) + len(cards) + len(tg_accounts) + len(frag_accounts)
        self.stdout.write(f"Processing {total} records...")

        # 3. Process records
        try:
            self.stdout.write("\nStarting migration...")
            
            # Re-save wallets
            for w in wallets:
                w.save(update_fields=['address', 'mnemonic'])
            self.stdout.write(f"  - Migrated {len(wallets)} wallets")
            
            # Re-save cards
            for c in cards:
                c.save(update_fields=['number'])
            self.stdout.write(f"  - Migrated {len(cards)} cards")

            # Re-save Telegram accounts
            for t in tg_accounts:
                t.save(update_fields=['phone', 'api_id', 'api_hash'])
            self.stdout.write(f"  - Migrated {len(tg_accounts)} telegram accounts")
                
            # Re-save Fragment accounts
            for f in frag_accounts:
                update_fields = []
                # If these fields are not None, re-encrypt them
                for field in ['stel_token', 'stel_ssid', 'stel_dt', 'stel_ton_token', 'hash', 'browser_state']:
                    if getattr(f, field):
                        update_fields.append(field)
                
                if update_fields:
                    f.save(update_fields=update_fields)
            self.stdout.write(f"  - Migrated {len(frag_accounts)} fragment accounts")
            
            self.stdout.write(self.style.SUCCESS("\n✅ MIGRATION COMPLETE!"))
            self.stdout.write("All records have been updated to the new AES-256-GCM format.")

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"❌ Error during migration: {e}"))
            self.stdout.write("Aborted. Some records may remain in the old format.")
