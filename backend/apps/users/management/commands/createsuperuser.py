from django.core.management.base import BaseCommand as CoreCommand


class Command(CoreCommand):
    help = "Create a superuser. If user with telegram_id exists, upgrade to superuser and set password."

    def add_arguments(self, parser):
        parser.add_argument(
            'telegram_id',
            nargs='?',
            type=int,
            help='Telegram ID for the superuser'
        )
        parser.add_argument(
            '-p', '--password',
            dest='password',
            help='Password for the superuser'
        )

    def handle(self, *app_labels, **options):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        
        telegram_id = options.get('telegram_id')
        password = options.get('password')
        
        # Get Telegram ID if not provided
        if telegram_id is None:
            while True:
                try:
                    telegram_id = int(input("Telegram ID: "))
                    break
                except (ValueError, EOFError):
                    print("Telegram ID must be a valid number.")
                    continue

        # Check if user with this telegram_id exists
        try:
            user = User.objects.get(telegram_id=telegram_id)
            self.stdout.write(
                self.style.WARNING(
                    f"User with Telegram ID {telegram_id} already exists. "
                    "Upgrading to superuser and setting password."
                )
            )
            
            # Get password if not provided
            if password is None:
                while True:
                    password = input("Password: ")
                    password_2 = input("Password (again): ")
                    
                    if password != password_2:
                        print("Passwords don't match. Try again.")
                        continue
                    break
            
            # Update user to superuser
            user.is_staff = True
            user.is_superuser = True
            user.is_active = True
            user.set_password(password)
            user.save()
            
            self.stdout.write(
                self.style.SUCCESS(
                    f"Superuser with Telegram ID {telegram_id} updated successfully."
                )
            )
            
        except User.DoesNotExist:
            # Create new superuser
            self.stdout.write(
                "User with this Telegram ID does not exist. Creating new superuser..."
            )
            
            # Get password if not provided
            if password is None:
                while True:
                    password = input("Password: ")
                    password_2 = input("Password (again): ")
                    
                    if password != password_2:
                        print("Passwords don't match. Try again.")
                        continue
                    break
            
            # Create superuser
            user = User.objects.create_superuser(
                telegram_id=telegram_id,
                password=password,
            )
            
            self.stdout.write(
                self.style.SUCCESS(
                    f"Superuser created successfully with Telegram ID {telegram_id}."
                )
            )
