from django import forms
from django.utils.translation import gettext_lazy as _

class TelegramOTPForm(forms.Form):
    code = forms.CharField(
        label=_("Authentication Code"),
        max_length=10,
        widget=forms.TextInput(attrs={
            'class': 'vTextField', 
            'placeholder': '12345',
            'autofocus': True
        }),
        help_text=_("Enter the code sent to your Telegram account.")
    )

    def clean_code(self):
        code = self.cleaned_data['code'].strip()
        if not code.isdigit():
            raise forms.ValidationError(_("The code must contain only digits."))
        return code
    
class TelegramPasswordForm(forms.Form):
    password = forms.CharField(
        label=_("Password"),
        widget=forms.PasswordInput(attrs={
            'class': 'vTextField',
            'placeholder': '********',
            'autofocus': True
        }),
        help_text=_("Enter your two-factor authentication password.")
    )