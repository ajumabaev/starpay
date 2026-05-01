from django.core.validators import RegexValidator, MinLengthValidator
from django.utils.translation import gettext_lazy as _

card_number_validator = RegexValidator(
    r'^\d{12,25}$',
    message=_('Enter a valid card number (12-25 digits).')
)
card_number_min_length = MinLengthValidator(
    12, message=_('Card number must be at least 12 digits.')
)

name_validator = RegexValidator(
    r'^[A-Za-zА-Яа-яЁё\s-]+$',
    message=_('Enter a valid name (letters only).')
)

surname_validator = RegexValidator(
    r'^[A-Za-zА-Яа-яЁё\s-]+$',
    message=_('Enter a valid surname (letters only).')
)
