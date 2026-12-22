from django.core.management.base import BaseCommand

from core import summary
from core.models import Record


class Command(BaseCommand):
    help = "Work out every lead's activity summary (last call, last email, email opened, count) again from its timeline."

    def handle(self, *args, **opts):
        n = summary.rebuild_all(Record)
        self.stdout.write(f"Updated {n} lead summaries.")
