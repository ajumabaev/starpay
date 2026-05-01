from django.contrib import admin
from .models import TelegramAccount, FragmentAccount
from .telegram.singleton import release_client
from .rate_limiter import TelegramRateLimiter
from django.utils.translation import gettext_lazy as _
from django.utils.html import format_html
from django.urls import reverse
from django.shortcuts import redirect, render
from django.contrib import messages
from django.http import JsonResponse
from .forms import TelegramOTPForm, TelegramPasswordForm
from asgiref.sync import async_to_sync, sync_to_async
from django.urls import path
from telethon import TelegramClient
from django.core.cache import cache
from django.template.response import TemplateResponse
from telethon.errors import (
    SessionPasswordNeededError,
    PhoneNumberInvalidError,
    PhoneCodeInvalidError,
    PhoneCodeExpiredError,
    PasswordHashInvalidError,
    PhoneCodeEmptyError,
    PhoneNumberOccupiedError,
    FloodWaitError,
    AuthRestartError,
)
from django import forms
import hashlib
import logging
import os
import time

logger = logging.getLogger(__name__)

def get_session_path(phone):
    """Create and return the session file path in the isolated volume."""
    hash_object = hashlib.sha256(phone.encode())
    # Use absolute path to match the Docker volume mount point
    session_dir = "/app/sessions"
    os.makedirs(session_dir, exist_ok=True)
    return os.path.join(session_dir, f"sess_{hash_object.hexdigest()[:12]}")

class AutomationAdminMixin:
    def _get_masked_value(self, value, max_full_chars=4, min_total_len=8):
        if not value:
            return _('Not set')
        val_str = str(value)
        if "🔒" in val_str:
            return val_str
        return val_str[:max_full_chars] + '****' + val_str[-max_full_chars:] if len(val_str) > min_total_len else '****'

    def _get_action_button_html(self, href, text):
        return format_html(
            '<a class="button" style="min-width: 100px; width: 100%; box-sizing: border-box; text-align: center; white-space: nowrap; display: block;" href="{}">{}</a>',
            href, text
        )

    def _get_badge_html(self, text, bg_color='#15803D', text_color='#FFFFFF'):
        return format_html(
            '<span style="background-color: {}; color: {}; '
            'padding: 4px 12px; border-radius: 4px; font-weight: bold; '
            'font-size: 11px; text-transform: uppercase; '
            'display: block; min-width: 100px; width: 100%; box-sizing: border-box; text-align: center; '
            'white-space: nowrap; box-shadow: 0 1px 2px rgba(0,0,0,0.1);">{}</span>',
            bg_color, text_color, text
        )

@admin.register(TelegramAccount)
class TelegramAccountAdmin(AutomationAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'masked_phone', 'masked_api_id', 'masked_api_hash', 'can_buy_fragment', 'can_monitor_payments', 'is_active', 'session_status_display', 'monitor_button', 'session_check_button', 'auth_button', 'logout_button', 'last_used')
    list_filter = ('can_buy_fragment', 'can_monitor_payments', 'is_authorized', 'is_active')
    search_fields = ()
    
    list_display_links = ('id', 'masked_phone')

    readonly_fields = ('last_used', 'is_authorized', 'session_file_path', 'masked_api_id', 'masked_api_hash', 'masked_phone')

    fieldsets = (
        (None, {
            'fields': ('phone', 'api_id', 'api_hash', 'can_buy_fragment', 'can_monitor_payments')
        }),
    )

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return self.readonly_fields
        return self.readonly_fields

    def get_fieldsets(self, request, obj=None):
        if obj:
            return (
                (_('Permissions'), {
                    'fields': ('can_buy_fragment', 'can_monitor_payments', 'is_active')
                }),
            )
        return self.fieldsets

    def save_model(self, request, obj, form, change):
        if change and 'is_active' in form.changed_data:
            # If admin explicitly changed is_active to False, lock it from auto-enabling.
            # If they changed it to True, unlock it (let system auto-manage again).
            obj.admin_disabled = not obj.is_active
        super().save_model(request, obj, form, change)

    def masked_api_id(self, obj):
        if not obj or not obj.api_id:
            return _('Not set')
        return self._get_masked_value(obj.api_id)

    masked_api_id.short_description = _('API ID')

    def masked_api_hash(self, obj):
        if not obj or not obj.api_hash:
            return _('Not set')
        return self._get_masked_value(obj.api_hash)

    masked_api_hash.short_description = _('API Hash')

    def masked_phone(self, obj):
        if not obj or not obj.phone:
            return _('Not set')
        return self._get_masked_value(obj.phone)

    masked_phone.short_description = _('Phone')

    def get_search_results(self, request, queryset, search_term):
        if search_term:
            phone_hash = hashlib.sha256(search_term.strip().encode('utf-8')).hexdigest()
            queryset = queryset.filter(phone_hash=phone_hash)
            return queryset, False
        return super().get_search_results(request, queryset, search_term)

    def status_tag(self, obj):
        if obj.is_active:
            color = 'green'
            status = 'Active'
        else:
            color = 'red'
            status = 'Inactive'
        return format_html('<span style="color: {};">{}</span>', color, status)

    status_tag.short_description = _("Status")
    status_tag.admin_order_field = 'status'

    def auth_button(self, obj):
        if not obj.is_authorized:
            href = reverse('admin:telegram-auth-otp', args=[obj.pk])
            return self._get_action_button_html(href, _("Authenticate"))
        return self._get_badge_html(_("Authorized"))
    
    auth_button.short_description = _("Authorization")

    def logout_button(self, obj):
        if obj.is_authorized:
            href = reverse('admin:telegram-logout', args=[obj.pk])
            return self._get_action_button_html(href, _('Logout'))
        return self._get_badge_html(_('Not Authenticated'), bg_color='#6B7280')

    logout_button.short_description = _('Logout')
    
    def monitor_button(self, obj):
        """Display monitor status or start button."""
        from .telegram.runner import is_monitor_running
        
        if is_monitor_running(obj.pk):
            return self._get_badge_html(_("Monitoring ACTIVE"), bg_color='#15803D')
        
        if obj.is_active and obj.can_monitor_payments and obj.is_authorized:
            href = reverse('admin:telegram-start-monitor', args=[obj.pk])
            return self._get_action_button_html(href, _("Start Monitor"))
        
        return self._get_badge_html(_("Unavailable"), bg_color='#6B7280')
    
    monitor_button.short_description = _("Payment Monitor")

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('<int:pk>/auth-otp/', self.admin_site.admin_view(self.auth_view), name='telegram-auth-otp'),
            path('<int:pk>/check/', self.admin_site.admin_view(self.check_status), name='telegram-check-session'),
            path('<int:pk>/logout/', self.admin_site.admin_view(self.logout_view), name='telegram-logout'),
            path('<int:pk>/start-monitor/', self.admin_site.admin_view(self.monitor_view), name='telegram-start-monitor'),
        ]
        return custom_urls + urls

    def logout_view(self, request, pk):
        obj = self.get_object(request, pk)
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED. Please ensure it is initialized by running 'initvault' in the container."))
            return redirect('admin:automation_telegramaccount_changelist')

        try:
            from .telegram.runner import run_coro_on_shared_loop
            async def _disconnect():
                from .telegram.singleton import get_account_locks, get_client, release_client
                _, lock = get_account_locks(obj.pk)
                if lock.locked():
                    logger.warning(f"Logout or other operation already in progress for account {obj.pk}")
                    raise Exception(_("Another operation is in progress for this account. Please wait."))
                
                async with lock:
                    try:
                        api_id = int(str(obj.api_id))
                        client = await get_client(obj.pk, get_session_path(obj.phone), api_id, str(obj.api_hash))
                        await client.log_out()
                    finally:
                        # Ensure we remove it from singleton cache since it's now invalid
                        await release_client(obj.pk)
            run_coro_on_shared_loop(_disconnect())
        except Exception:
            logger.exception('Telegram logout failed for account %s', pk)
            # Try to delete file manually even if API logout fail
            try:
                possible_file = f"{obj.session_file_path}.session"
                if os.path.exists(possible_file):
                    os.remove(possible_file)
            except Exception:
                pass
        obj.is_authorized = False
        obj.session_file_path = ''
        obj.is_active = False
        obj.save(update_fields=['is_authorized', 'session_file_path', 'is_active'])
        obj.clear_session_cache()
        
        # Stop monitoring if it was running with this account
        from .telegram.runner import stop_monitor
        stop_monitor(obj.pk)
        messages.success(request, _('Telegram account logged out successfully.'))
        return redirect('admin:automation_telegramaccount_changelist')

    def monitor_view(self, request, pk):
        """Manually trigger monitor startup."""
        obj = self.get_object(request, pk)
        from .telegram.runner import ensure_monitor_running, is_monitor_running
        
        if not obj.is_authorized or not obj.can_monitor_payments or not obj.is_active:
            messages.error(request, _("This account is not valid or not marked for monitoring."))
            return redirect('admin:automation_telegramaccount_changelist')

        if is_monitor_running(obj.pk):
            messages.warning(request, _("Monitoring is already active on the server."))
            return redirect('admin:automation_telegramaccount_changelist')
        
        try:
            ensure_monitor_running(obj)
            messages.success(request, _("Payment monitoring spawned successfully!"))
        except Exception as e:
            messages.error(request, _("Failed to start monitor: %(error)s") % {'error': str(e)})
            
        return redirect('admin:automation_telegramaccount_changelist')

    def check_status(self, request, pk):
        """Check session status and update cache"""
        obj = self.get_object(request, pk)
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED. Please ensure it is initialized (run 'initvault')."))
            return redirect('admin:automation_telegramaccount_changelist')

        # Force a fresh check (bypass cache) when user manually clicks Check
        is_valid = obj.check_session(use_cache=False)
        
        if is_valid:
            messages.success(request, _("Session is valid."))
        else:
            messages.error(request, _("Session is not valid!"))
        return redirect('admin:automation_telegramaccount_changelist')

    def session_status_display(self, obj):
        """
        Display only the session status (Valid/Not Valid).
        Uses cached status (15-minute timeout) to avoid hitting Telegram on every list view.
        """
        # Use cached status if available, otherwise use is_authorized flag
        cached_status = obj.get_cached_session_status()
        is_valid = cached_status if cached_status is not None else obj.is_authorized
        
        if is_valid:
            return format_html('<span style="background-color: {}; color: {}; '
                'padding: 4px 12px; border-radius: 4px; font-weight: bold; '
                'font-size: 11px; text-transform: uppercase; '
                'display: inline-block; min-width: 90px; text-align: center; '
                'box-shadow: 0 1px 2px rgba(0,0,0,0.1);">{}</span>',
                '#15803D', '#FFFFFF', _("Valid"))
        return format_html('<span style="background-color: {}; color: {}; '
            'padding: 4px 12px; border-radius: 4px; font-weight: bold; '
            'font-size: 11px; text-transform: uppercase; '
            'display: inline-block; min-width: 90px; text-align: center; '
            'box-shadow: 0 1px 2px rgba(0,0,0,0.1);">{}</span>',
            '#DC2626', '#FFFFFF', _("Not Valid"))
    
    session_status_display.short_description = _("Session Status")

    def session_check_button(self, obj):
        """Display only the check button"""
        href = reverse('admin:telegram-check-session', args=[obj.pk])
        return self._get_action_button_html(href, _("Check"))
    
    session_check_button.short_description = _("Check Session")

    def auth_view(self, request, pk):
        obj = self.get_object(request, pk)
        if obj is None:
            messages.error(request, _("Telegram account not found."))
            return redirect('admin:automation_telegramaccount_changelist')
        
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED. Please run 'initvault' before authenticating accounts."))
            return redirect('admin:automation_telegramaccount_changelist')

        step = request.POST.get("step", "otp")
        is_password_step = (step == "password")

        if request.method == 'POST':
            if is_password_step:
                form = TelegramPasswordForm(request.POST)
            else:
                form = TelegramOTPForm(request.POST)

            if form.is_valid():
                try:
                    async def do_auth():
                        from .telegram.singleton import get_account_locks, get_client
                        _, lock = get_account_locks(obj.pk)
                        
                        # Use non-blocking check to fail fast for duplicate clicks
                        if lock.locked():
                            logger.warning(f"Auth already in progress for account {obj.pk}")
                            raise Exception(_("Authentication is already in progress. Please wait."))
                            
                        async with lock:
                            for attempt in range(2):
                                # Ensure any background monitors are paused while we re-auth
                                await release_client(obj.pk)
                                
                                try:
                                    api_id_int = int(str(obj.api_id))
                                    # Use singleton client instead of creating a new one
                                    client = await get_client(obj.pk, get_session_path(obj.phone), api_id_int, str(obj.api_hash))
                                except (ValueError, TypeError, Exception) as e:
                                    raise
                                try:
                                    # Apply rate limiting for sign_in (connection is already serialised by get_client)
                                    if not is_password_step:
                                        await TelegramRateLimiter.async_check_and_wait(obj.pk, 'sign_in')
                                        code = form.cleaned_data['code']
                                        phone_code_hash = cache.get(f"auth_hash_{obj.pk}")
                                        if not phone_code_hash:
                                            raise Exception(_("Authentication hash expired. Please request a new code."))
                                        await client.sign_in(obj.phone, code, phone_code_hash=phone_code_hash)
                                    else:
                                        await TelegramRateLimiter.async_check_and_wait(obj.pk, 'sign_in')
                                        pwd = form.cleaned_data['password']
                                        await client.sign_in(password=pwd)
    
                                    TelegramRateLimiter.record_request()
                                    return
                                except AuthRestartError:
                                    try:
                                        import os
                                        os.remove(f"{get_session_path(obj.phone)}.session")
                                    except Exception:
                                        pass
                                    if attempt == 0:
                                        continue
                                    raise Exception(_("Authentication process was restarted by Telegram. Please start over."))
                                except ConnectionError:
                                    if attempt == 0:
                                        continue
                                    raise Exception(_("Telegram connection lost unexpectedly. Please try again."))
                                finally:
                                    # We don't necessarily disconnect here if we want to keep it in the singleton,
                                    # but for AUTH views it's safer to release to ensure a clean state
                                    await release_client(obj.pk)

                    from .telegram.runner import run_coro_on_shared_loop
                    run_coro_on_shared_loop(do_auth())
                    obj.is_authorized = True
                    obj.session_file_path = get_session_path(obj.phone)
                    obj.save()
                    # Clear cache after successful auth so fresh check runs next time
                    obj.clear_session_cache()
                    messages.success(request, _("Authentication successful!"))
                    return redirect('admin:automation_telegramaccount_changelist')

                except SessionPasswordNeededError:
                    form = TelegramPasswordForm()
                    is_password_step = True
                    messages.warning(request, _("Password required. Please enter your 2FA password."))
                except PhoneCodeInvalidError:
                    messages.error(request, _("The code you entered is invalid. Please check and try again."))
                except PhoneCodeExpiredError:
                    messages.error(request, _("The code has expired. Please request a new code."))
                    return redirect(request.path)
                except PhoneCodeEmptyError:
                    messages.error(request, _("Please enter a code."))
                except PasswordHashInvalidError:
                    messages.error(request, _("The 2FA password you entered is incorrect. Please try again."))
                except FloodWaitError as e:
                    messages.error(request, _("Too many attempts. Please wait %(seconds)d seconds before trying again.") % {'seconds': e.seconds})
                except AuthRestartError:
                    messages.error(request, _("Authentication process was restarted. Please start over."))
                    return redirect(request.path)
                except PhoneNumberInvalidError:
                    messages.error(request, _("The phone number format is invalid."))
                except PhoneNumberOccupiedError:
                    messages.error(request, _("This phone number is already registered with Telegram."))
                except Exception as e:
                    messages.error(request, _("An error occurred: %(error)s") % {'error': str(e)})
        else:
            form = TelegramOTPForm()
            try:
                async def send():
                    from .telegram.singleton import get_account_locks, get_client
                    _, lock = get_account_locks(obj.pk)
                    
                    if lock.locked():
                        logger.warning(f"Auth already in progress for account {obj.pk}")
                        raise Exception(_("Authentication is already in progress. Please wait."))

                    async with lock:
                        for attempt in range(2):
                            # Ensure any background connections are closed before auth
                            await release_client(obj.pk)
                            
                            try:
                                api_id_int = int(str(obj.api_id))
                                client = await get_client(obj.pk, get_session_path(obj.phone), api_id_int, str(obj.api_hash))
                            except (ValueError, TypeError, Exception) as e:
                                raise
                            try:
                                await TelegramRateLimiter.async_check_and_wait(obj.pk, 'send_code_request')
                                sent = await client.send_code_request(obj.phone)
                                TelegramRateLimiter.record_request()
                                cache.set(f"auth_hash_{obj.pk}", sent.phone_code_hash, 600)
                                return
                            except AuthRestartError:
                                try:
                                    import os
                                    os.remove(f"{get_session_path(obj.phone)}.session")
                                except Exception:
                                    pass
                                if attempt == 0:
                                    continue
                                raise Exception(_("Authentication process was restarted by Telegram. Please try again."))
                            except ConnectionError:
                                if attempt == 0:
                                    continue
                                raise Exception(_("Telegram connection lost unexpectedly. Please try again."))
                            except Exception as e:
                                raise
                            finally:
                                # For auth views, we release client to avoid holding it indefinitely
                                await release_client(obj.pk)
                from .telegram.runner import run_coro_on_shared_loop
                run_coro_on_shared_loop(send())
            except PhoneNumberInvalidError:
                messages.error(request, _("The phone number format is invalid."))
                return redirect('admin:automation_telegramaccount_changelist')
            except PhoneNumberOccupiedError:
                messages.error(request, _("This phone number is already registered with Telegram."))
                return redirect('admin:automation_telegramaccount_changelist')
            except FloodWaitError as e:
                messages.error(request, _("Too many attempts. Please wait %(seconds)d seconds before trying again.") % {'seconds': e.seconds})
                return redirect('admin:automation_telegramaccount_changelist')
            except AuthRestartError:
                messages.error(request, _("Authentication process was restarted. Please try again."))
                return redirect('admin:automation_telegramaccount_changelist')
            except Exception as e:
                messages.error(request, _("Error sending verification code: %(error)s") % {'error': str(e)})
                return redirect('admin:automation_telegramaccount_changelist')

        current_step_value = "password" if is_password_step else "otp"
        form.fields['step'] = forms.CharField(widget=forms.HiddenInput(), initial=current_step_value)

        admin_form = admin.helpers.AdminForm(
            form,
            [(None, {'fields': list(form.fields.keys())})],
            {}
        )

        context = {
            **self.admin_site.each_context(request),
            'title': _("Enter 2FA Password") if is_password_step else _("Enter OTP"),
            'adminform': admin_form,
            'object_id': pk,
            'original': obj,
            'is_popup': False,
            'media': self.media + admin_form.media,
            'inline_admin_formsets': [],
            'errors': admin.helpers.AdminErrorList(form, []),
            'app_label': self.model._meta.app_label,
            'opts': self.model._meta,
            'has_view_permission': self.has_view_permission(request, obj),
            'has_add_permission': False,
            'has_change_permission': True,
            'has_delete_permission': False,
            'has_editable_inline_admin_formsets': False,
            'add': False,
            'change': True,
            'save_as': False,
            'show_delete': False,
            'show_save_and_continue': False,
            'show_save_and_add_another': False,
        }
    
        return TemplateResponse(request, "admin/change_form.html", context)


@admin.register(FragmentAccount)
class FragmentAccountAdmin(AutomationAdminMixin, admin.ModelAdmin):
    change_form_template = 'admin/automation/fragmentaccount/change_form.html'
    list_display = ('id', 'masked_telegram_account', 'masked_stel_token', 'masked_stel_dt', 'masked_stel_ton_token', 'masked_hash', 'is_active', 'fragment_status_display', 'wallet_status_display', 'fragment_check_button', 'fragment_auth_button', 'fragment_logout_button', 'connect_ton_button', 'check_ton_button', 'last_used')
    list_filter = ('is_authorized', 'is_active')
    search_fields = ('telegram_account__phone',)
    
    list_display_links = ('id', 'masked_telegram_account')

    readonly_fields = ('telegram_account', 'masked_stel_token', 'masked_stel_ssid', 'masked_stel_dt', 'masked_stel_ton_token', 'masked_hash', 'masked_browser_state', 'connect_link_display', 'last_used', 'is_authorized', 'last_auth_at')

    fieldsets = (
        (None, {
            'fields': ('telegram_account',)
        }),
        (_('Fragment Credentials'), {
            'fields': ('masked_stel_token', 'masked_stel_ssid', 'masked_stel_dt', 'masked_stel_ton_token', 'masked_hash')
        }),
        (_('TON Connect'), {
            'fields': ('connect_link_display', 'qr_code')
        }),
        (_('Browser State'), {
            'fields': ('masked_browser_state',)
        }),
        (_('Status'), {
            'fields': ('is_active', 'is_authorized', 'last_auth_at', 'last_used')
        }),
    )

    fieldsets = (
        (None, {
            'fields': ('telegram_account',)
        }),
        (_('Fragment Credentials'), {
            'fields': ('masked_stel_token', 'masked_stel_ssid', 'masked_stel_dt', 'masked_stel_ton_token', 'masked_hash')
        }),
        (_('TON Connect'), {
            'fields': ('connect_link_display', 'qr_code')
        }),
        (_('Browser State'), {
            'fields': ('masked_browser_state',)
        }),
        (_('Status'), {
            'fields': ('is_active', 'is_authorized', 'last_auth_at', 'last_used')
        }),
    )
    
    def connect_link_display(self, obj):
        if obj.connect_link:
            return format_html(
                '<a href="{0}" target="_blank" style="'
                'background-color: #007bff; '
                'color: white; '
                'padding: 5px 12px; '
                'border-radius: 4px; '
                'text-decoration: none; '
                'font-weight: bold; '
                'display: inline-block; '
                'box-shadow: 0 2px 4px rgba(0,0,0,0.2);'
                '">{1}</a>',
                obj.connect_link,
                _("Open TON Connect")
            )
        return format_html('<span style="color: #999;">{0}</span>', _("Недоступно"))

    connect_link_display.short_description = _("TON Connect Link")

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields

    def get_fieldsets(self, request, obj=None):
        fieldsets = [
            (_('Status'), {
                'fields': ('is_active',),
            }),
        ]

        if obj and (obj.connect_link or obj.qr_code):
            fieldsets.append((_('TON Connect'), {
                'fields': ('connect_link_display', 'qr_code'),
            }))

        return fieldsets

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == 'qr_code':
            from django import forms
            from django.utils.html import format_html
            
            class QRCodeWidget(forms.Textarea):
                def render(self, name, value, attrs=None, renderer=None):
                    if value and value.startswith('data:image'):
                        html = format_html('<img src="{}" style="max-width: 200px; max-height: 200px; border: 1px solid #ccc; padding: 5px;" /><br>', value)
                        return html
                    return super().render(name, value, attrs, renderer)
            
            kwargs['widget'] = QRCodeWidget(attrs={'readonly': 'readonly', 'rows': 2})
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def masked_stel_token(self, obj):
        return self._get_masked_value(obj.stel_token)

    masked_stel_token.short_description = _('Token')

    def masked_stel_ssid(self, obj):
        return self._get_masked_value(obj.stel_ssid)

    masked_stel_ssid.short_description = _('SSID')

    def masked_stel_dt(self, obj):
        return self._get_masked_value(obj.stel_dt)

    masked_stel_dt.short_description = _('DT')

    def masked_stel_ton_token(self, obj):
        return self._get_masked_value(obj.stel_ton_token)

    masked_stel_ton_token.short_description = _('Ton Token')

    def masked_hash(self, obj):
        return self._get_masked_value(obj.hash)

    masked_hash.short_description = _('Hash')

    def masked_telegram_account(self, obj):
        if not obj.telegram_account or not obj.telegram_account.phone:
            return _('Not set')
        return self._get_masked_value(obj.telegram_account.phone, max_full_chars=3, min_total_len=5)

    masked_telegram_account.short_description = _('Telegram Account')

    def masked_browser_state(self, obj):
        return _('Stored') if obj.browser_state else _('Not set')

    masked_browser_state.short_description = _('Browser State')

    def stel_token_display(self, obj):
        if obj.stel_token:
            return self._get_masked_value(obj.stel_token)
        return _("Not set")
    
    stel_token_display.short_description = _("Token")

    def save_model(self, request, obj, form, change):
        if change and 'is_active' in form.changed_data:
            obj.admin_disabled = not obj.is_active
        super().save_model(request, obj, form, change)

    def has_add_permission(self, request):
        return False

    def delete_view(self, request, object_id, extra_context=None):
        # Prevent manual access to delete view for FragmentAccount
        messages.error(request, _("Fragment accounts cannot be deleted manually. Delete the associated Telegram account instead."))
        return redirect('admin:automation_fragmentaccount_changelist')
    
    def response_action(self, request, queryset):
        # Prevent delete_selected action
        if request.POST.get('action') == 'delete_selected':
            messages.error(request, _("Fragment accounts cannot be deleted manually. Delete the associated Telegram accounts instead."))
            return redirect('admin:automation_fragmentaccount_changelist')
        return super().response_action(request, queryset)

    def fragment_auth_button(self, obj):
        if not obj.is_authorized:
            href = reverse('admin:fragment-auth', args=[obj.pk])
            return self._get_action_button_html(href, _("Authenticate"))
        return self._get_badge_html(_("Authorized"))
    
    fragment_auth_button.short_description = _("Fragment Auth")

    def fragment_status_display(self, obj):
        """
        Display Fragment authorization status.
        """
        if obj.is_authorized:
            return self._get_badge_html(_("Valid"))
        return self._get_badge_html(_("Not Valid"), bg_color='#DC2626')
    
    fragment_status_display.short_description = _("Fragment Status")

    def wallet_status_display(self, obj):
        """
        Display wallet connection status.
        """
        if obj.stel_ton_token:
            return self._get_badge_html(_("Valid"))
        return self._get_badge_html(_("Invalid"), bg_color='#DC2626')
    
    wallet_status_display.short_description = _("Wallet Status")

    def qr_code_display(self, obj):
        if obj.qr_code and obj.qr_code.startswith('data:image'):
            return format_html('<img src="{}" style="max-width: 200px; max-height: 200px;" />', obj.qr_code)
        return _("Not available")
    
    qr_code_display.short_description = _("QR Code")

    def fragment_check_button(self, obj):
        """Display only the check button"""
        href = reverse('admin:fragment-check', args=[obj.pk])
        return self._get_action_button_html(href, _("Check"))
    
    fragment_check_button.short_description = _("Check Fragment")

    def connect_ton_button(self, obj):
        """Display connect TON button or Connected badge"""
        if obj.stel_ton_token:
            return self._get_badge_html(_("Connected"))
                
        href = reverse('admin:fragment-connect-ton', args=[obj.pk])
        return self._get_action_button_html(href, _("Connect TON"))
    
    connect_ton_button.short_description = _("Connect TON")

    def check_ton_button(self, obj):
        """Display check TON button"""
        href = reverse('admin:fragment-check-ton', args=[obj.pk])
        return self._get_action_button_html(href, _("Check TON"))
    
    check_ton_button.short_description = _("Check TON")

    def fragment_logout_button(self, obj):
        if obj.is_authorized:
            href = reverse('admin:fragment-logout', args=[obj.pk])
            return self._get_action_button_html(href, _('Logout'))
        return self._get_badge_html(_('Not Authenticated'), bg_color='#6B7280')

    fragment_logout_button.short_description = _('Logout')

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('<int:pk>/fragment-auth/', self.admin_site.admin_view(self.fragment_auth_view), name='fragment-auth'),
            path('<int:pk>/fragment-check/', self.admin_site.admin_view(self.fragment_check_status), name='fragment-check'),
            path('<int:pk>/fragment-logout/', self.admin_site.admin_view(self.fragment_logout_view), name='fragment-logout'),
            path('<int:pk>/connect-ton/', self.admin_site.admin_view(self.connect_ton_view), name='fragment-connect-ton'),
            path('<int:pk>/connect-ton-status/', self.admin_site.admin_view(self.connect_ton_status_view), name='fragment-connect-ton-status'),
            path('<int:pk>/check-ton/', self.admin_site.admin_view(self.check_ton_view), name='fragment-check-ton'),
        ]
        return custom_urls + urls

    def fragment_logout_view(self, request, pk):
        obj = self.get_object(request, pk)
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED. Please run 'initvault' to safely clear credentials."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        obj.is_authorized = False
        obj.stel_ssid = ''
        obj.stel_token = ''
        obj.stel_dt = ''
        obj.stel_ton_token = None
        obj.hash = ''
        obj.browser_state = None
        obj.save(update_fields=['is_authorized', 'stel_ssid', 'stel_token', 'stel_dt', 'stel_ton_token', 'hash', 'browser_state'])
        messages.success(request, _('Fragment account logged out and credentials cleared.'))
        return redirect('admin:automation_fragmentaccount_changelist')

    def change_view(self, request, object_id, form_url='', extra_context=None):
        extra_context = extra_context or {}
        ton_connect_active = request.GET.get('ton_connect') == '1'
        obj = self.get_object(request, object_id)
        
        # Check if we should start polling
        # We start if ton_connect is requested AND we don't have a valid token yet.
        # "🔒" check ensures we don't skip polling just because the vault is momentarily locked.
        has_valid_token = bool(obj.stel_ton_token) and "🔒" not in str(obj.stel_ton_token)

        if ton_connect_active and obj and not has_valid_token:
            extra_context['ton_connect_poll_url'] = reverse('admin:fragment-connect-ton-status', args=[obj.pk])
            extra_context['ton_connect_done_redirect_url'] = reverse('admin:automation_fragmentaccount_changelist')
            extra_context['ton_connect_poll_interval_ms'] = 3000

        return super().change_view(request, object_id, form_url, extra_context)

    def connect_ton_status_view(self, request, pk):
        obj = self.get_object(request, pk)
        if obj is None:
            return JsonResponse({'ready': False}, status=404)
        
        # Ensure we have the latest data from the background thread
        obj.refresh_from_db()

        # A token is 'ready' only if it's truthy AND not a Vault error placeholder
        is_ready = bool(obj.stel_ton_token) and "🔒" not in str(obj.stel_ton_token)

        return JsonResponse({
            'ready': is_ready,
            'has_qr': bool(obj.connect_link or obj.qr_code),
        })

    def fragment_check_status(self, request, pk):
        """Check Fragment account status deeply by hitting the real page in background"""
        from .fragment.client import FragmentBrowserAuth
        from .telegram.runner import run_coro_on_shared_loop

        obj = self.get_object(request, pk)
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED (Initialization Required)."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        if not obj.browser_state:
            messages.error(request, _("No browser state saved. Cannot validate session deeply."))
            return redirect('admin:automation_fragmentaccount_changelist')

        try:
            client = FragmentBrowserAuth()
            stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, updated_browser_state = run_coro_on_shared_loop(client.refresh_hash(obj.browser_state))
            
            if frag_hash and stel_token:
                obj.stel_ssid = stel_ssid or obj.stel_ssid
                obj.stel_token = stel_token
                obj.stel_dt = stel_dt or obj.stel_dt
                obj.stel_ton_token = stel_ton_token or obj.stel_ton_token
                obj.hash = frag_hash
                if updated_browser_state:
                    obj.browser_state = updated_browser_state
                obj.save()
                messages.success(request, _("Fragment account session and hash are perfectly valid!"))
            else:
                messages.error(request, _("Fragment session has expired or is invalid. Please re-authenticate."))
                obj.stel_token = ''
                obj.stel_ssid = ''
                obj.stel_dt = ''
                obj.hash = ''
                obj.save()
        except Exception as e:
            messages.error(request, f"Validation check failed: {e}")

        return redirect('admin:automation_fragmentaccount_changelist')

    def fragment_auth_view(self, request, pk):
        """Handler for Fragment auth button - runs actual authentication"""
        obj = self.get_object(request, pk)
        
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED. Please run 'initvault' first."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        # Check if Telegram account is authenticated and has Fragment permission
        try:
            tg_acc = obj.telegram_account
        except Exception as e:
            logger.error(f"Error accessing telegram_account: {e}")
            raise

        if not tg_acc.is_authorized:
            messages.error(request, _("Telegram account is not authenticated. Please authenticate Telegram account first."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        if not tg_acc.can_buy_fragment:
            messages.error(request, _("Telegram account does not have Fragment access permission."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        try:
            from .fragment.client import fragment_auto_auth
            from .telegram.runner import schedule_coro_on_shared_loop
            
            # Use schedule_coro_on_shared_loop to run in background
            schedule_coro_on_shared_loop(fragment_auto_auth.run_auth_flow(obj.id))
            messages.info(request, _("Fragment authentication started in the background. Please refresh this page in 30-60 seconds to see the result."))
        except Exception as e:
            logger.error(f"Error starting background auth: {e}")
            messages.error(request, f"Error: {str(e)}")
        
        return redirect('admin:automation_fragmentaccount_changelist')

    def connect_ton_view(self, request, pk):
        """Handler for Connect TON button."""
        obj = self.get_object(request, pk)
        from core.vault import vault
        if not vault.is_unlocked():
            messages.error(request, _("The Vault is currently LOCKED."))
            return redirect(reverse('admin:automation_fragmentaccount_change', args=[pk]))

        change_url = reverse('admin:automation_fragmentaccount_change', args=[pk])
        change_url_with_poll = f'{change_url}?ton_connect=1'

        if not obj.is_authorized:
            messages.error(request, _("Fragment account is not authorized. Please authenticate Fragment first."))
            return redirect(change_url)

        if not obj.browser_state:
            messages.error(request, _("No browser state available. Please authenticate Fragment first."))
            return redirect(change_url)

        try:
            from .fragment.client import FragmentBrowserAuth
            from .telegram.runner import run_coro_on_shared_loop

            client = FragmentBrowserAuth()
            client._fragment_account_id = obj.pk
            obj_id = obj.pk

            async def on_qr_ready(connect_link, qr_code):
                """Persist QR + link immediately so admin can see them on redirect."""
                from .models import FragmentAccount

                def _save():
                    account = FragmentAccount.objects.get(pk=obj_id)
                    account.connect_link = connect_link or ''
                    account.qr_code = qr_code or ''
                    account.save(update_fields=['connect_link', 'qr_code'])

                await sync_to_async(_save, thread_sensitive=False)()

            connect_link, qr_code, bg_thread = run_coro_on_shared_loop(client.get_ton_connect_info(
                obj.browser_state, on_qr_ready=on_qr_ready
            ))

            if connect_link or qr_code:
                messages.success(request, _("TON connect flow started successfully."))
            elif bg_thread is not None:
                messages.warning(request, _("TON connect flow started, but QR data is not ready yet. Refresh the account page in a few seconds."))
            else:
                messages.error(request, _("Failed to start TON connect flow."))
                return redirect(change_url)

            return redirect(change_url_with_poll)

        except Exception as e:
            messages.error(request, f"Error: {str(e)}")
            return redirect(change_url)



    def check_ton_view(self, request, pk):
        """Handler for Check TON button"""
        obj = self.get_object(request, pk)
        from core.vault import vault
        if not vault.is_unlocked:
            messages.error(request, _("The Vault is currently LOCKED. Please unlock it to verify TON connection."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        if not obj.browser_state:
            messages.error(request, _("No browser state available."))
            return redirect('admin:automation_fragmentaccount_changelist')
        
        try:
            from .fragment.client import FragmentBrowserAuth
            from .telegram.runner import run_coro_on_shared_loop
            
            client = FragmentBrowserAuth()
            ton_token = run_coro_on_shared_loop(client.check_ton_token(obj.browser_state))
            
            if ton_token:
                obj.stel_ton_token = ton_token
                obj.save()
                messages.success(request, _("TON token retrieved and saved."))
            else:
                # Clear the stale token so the UI shows "Connect TON" instead of "Connected"
                obj.stel_ton_token = None
                obj.save(update_fields=['stel_ton_token'])
                messages.error(request, _("TON token not found. Wallet may not be connected."))
        except Exception as e:
            messages.error(request, f"Error: {str(e)}")
        
        return redirect('admin:automation_fragmentaccount_changelist')