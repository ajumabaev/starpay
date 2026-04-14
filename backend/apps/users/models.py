from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from core.constants import Languages

class UserManager(BaseUserManager):
    def create_user(self, telegram_id, password=None, **extra_fields):
        if not telegram_id:
            raise ValueError(_('The Telegram ID must be set'))
        
        user = self.model(telegram_id=telegram_id, **extra_fields)
        
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
            
        user.save(using=self._db)
        return user

    def create_superuser(self, telegram_id=None, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('is_test', False)

        if telegram_id is None:
            telegram_id = extra_fields.get('telegram_id')

        if not telegram_id:
            raise ValueError(_('Superuser must have a Telegram ID.'))

        return self.create_user(telegram_id=telegram_id, password=password, **extra_fields)

class User(AbstractBaseUser, PermissionsMixin):
    telegram_id = models.BigIntegerField(null=True, blank=True, unique=True, verbose_name=_("Telegram ID"), db_index=True)
    password = models.CharField(_("password"), max_length=128, null=True, blank=True)
    language = models.CharField(max_length=10, choices=Languages.CHOICES, default='en', verbose_name=_("Language"))
    
    is_staff = models.BooleanField(default=False, verbose_name=_("Staff"))
    is_active = models.BooleanField(default=True, verbose_name=_("Active"))
    is_superuser = models.BooleanField(default=False, verbose_name=_("Superuser"))
    is_test = models.BooleanField(default=False, verbose_name=_("Test"))
    date_joined = models.DateTimeField(default=timezone.now, verbose_name=_("Date joined"))
    penalty_level = models.IntegerField(default=0, verbose_name=_("Penalty Level"))
    cancel_restricted_until = models.DateTimeField(null=True, blank=True, verbose_name=_('Cancel Restricted Until'))
    last_penalty_at = models.DateTimeField(null=True, blank=True, verbose_name=_('Last Penalty At'))

    objects = UserManager()

    USERNAME_FIELD = 'telegram_id'
    REQUIRED_FIELDS = []

    class Meta:
        db_table = 'users'
        verbose_name = _("User")
        verbose_name_plural = _("Users")

    def __str__(self):
        if self.telegram_id:
            return str(self.telegram_id)
        return str(_("ID №%(id)d")) % {'id': self.id}