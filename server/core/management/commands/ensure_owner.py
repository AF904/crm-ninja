import os

from django.core.management.base import BaseCommand

from core.models import User


class Command(BaseCommand):
    help = "Create the first Owner account from CRM_OWNER_USERNAME / CRM_OWNER_PASSWORD if no owner exists."

    def handle(self, *args, **opts):
        if User.objects.filter(role=User.Role.OWNER).exists():
            return
        username = os.environ.get("CRM_OWNER_USERNAME", "admin")
        password = os.environ.get("CRM_OWNER_PASSWORD")
        if not password:
            self.stdout.write(self.style.WARNING("No owner yet. Set CRM_OWNER_PASSWORD (and CRM_OWNER_USERNAME) to create one."))
            return
        u, _ = User.objects.get_or_create(username=username, defaults={"name": os.environ.get("CRM_OWNER_NAME", username), "email": os.environ.get("CRM_OWNER_EMAIL", "")})
        u.role = User.Role.OWNER
        u.is_staff = u.is_superuser = True
        u.set_password(password)
        u.save()
        self.stdout.write(self.style.SUCCESS(f"Owner account '{username}' is ready."))
