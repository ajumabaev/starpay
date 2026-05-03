import secrets

from core.constants import Languages
from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    def create_user(self, telegram_id, password=None, **extra_fields):
        if not telegram_id:
            raise ValueError(_("The Telegram ID must be set"))

        user = self.model(telegram_id=telegram_id, **extra_fields)

        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()

        user.save(using=self._db)
        return user

    def create_superuser(self, telegram_id=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("is_test", False)

        if telegram_id is None:
            telegram_id = extra_fields.get("telegram_id")

        if not telegram_id:
            raise ValueError(_("Superuser must have a Telegram ID."))

        return self.create_user(
            telegram_id=telegram_id, password=password, **extra_fields
        )


class User(AbstractBaseUser, PermissionsMixin):
    telegram_id = models.BigIntegerField(
        null=True, blank=True, unique=True, verbose_name=_("Telegram ID"), db_index=True
    )
    telegram_username = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("Username")
    )
    telegram_first_name = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("First Name")
    )
    telegram_last_name = models.CharField(
        max_length=255, null=True, blank=True, verbose_name=_("Last Name")
    )
    password = models.CharField(_("password"), max_length=128, null=True, blank=True)
    language = models.CharField(
        max_length=10,
        choices=Languages.CHOICES,
        null=True,
        blank=True,
        default=None,
        verbose_name=_("Language"),
    )

    referral_code = models.CharField(
        max_length=16,
        unique=True,
        blank=True,
        db_index=True,
        verbose_name=_("Referral Code"),
    )
    referred_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invited_users",
        verbose_name=_("Referred By"),
    )

    is_staff = models.BooleanField(default=False, verbose_name=_("Staff"))
    is_active = models.BooleanField(default=True, verbose_name=_("Active"))
    is_superuser = models.BooleanField(default=False, verbose_name=_("Superuser"))
    is_test = models.BooleanField(default=False, verbose_name=_("Test"))
    date_joined = models.DateTimeField(
        default=timezone.now, verbose_name=_("Date joined")
    )
    penalty_level = models.IntegerField(default=0, verbose_name=_("Penalty Level"))
    cancel_restricted_until = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Cancel Restricted Until")
    )
    last_penalty_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Last Penalty At")
    )

    objects = UserManager()

    USERNAME_FIELD = "telegram_id"
    REQUIRED_FIELDS = []

    class Meta:
        db_table = "users"
        verbose_name = _("User")
        verbose_name_plural = _("Users")

    def save(self, *args, **kwargs):
        if not self.referral_code:
            import string
            
            alphabet = string.ascii_letters + string.digits
            while True:
                code = ''.join(secrets.choice(alphabet) for _ in range(16))
                
                has_letter = any(c.isalpha() for c in code)
                has_number = any(c.isdigit() for c in code)
                
                if has_letter and has_number:
                    if not User.objects.filter(referral_code=code).exists():
                        self.referral_code = code
                        
                        # Ensure the new code is persisted even if update_fields is used
                        if 'update_fields' in kwargs and kwargs['update_fields'] is not None:
                            kwargs['update_fields'] = set(kwargs['update_fields']) | {'referral_code'}
                        break

        # Check immutability of referred_by if editing existing instance
        if self.pk:
            orig = User.objects.get(pk=self.pk)
            if orig.referred_by and self.referred_by != orig.referred_by:
                self.referred_by = orig.referred_by  # Restore originally set value

        super().save(*args, **kwargs)

        # Invalidate JWT user cache so dynamic attributes like language stay fresh
        if self.pk:
            from django.core.cache import cache

            cache.delete(f"jwt_user:{self.pk}")

    def get_display_name(self):
        if self.telegram_first_name:
            return self.telegram_first_name
        if self.telegram_username:
            return self.telegram_username
        if self.telegram_id:
            return str(self.telegram_id)
        return str(self.pk)

    def __str__(self):
        if self.telegram_id:
            return str(self.telegram_id)
        return str(_("ID №%(id)d")) % {"id": self.pk}
