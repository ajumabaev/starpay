import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')

application = get_wsgi_application()

# Note: sync_finance_data() is now handled by APScheduler
# No need to call it here - scheduler will manage periodic updates