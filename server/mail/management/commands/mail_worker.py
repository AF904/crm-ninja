import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from mail import engine

log = logging.getLogger("mail")


class Command(BaseCommand):
    help = "Send scheduled email, run drips and blasts, and pull in new mail. Runs until stopped."

    def add_arguments(self, p):
        p.add_argument("--once", action="store_true", help="Run one pass and exit.")
        p.add_argument("--every", type=int, default=15, help="Seconds between passes.")
        p.add_argument("--sync-every", type=int, default=120, help="Seconds between mailbox checks.")

    def handle(self, *a, once=False, every=15, sync_every=120, **kw):
        self.stdout.write("CRM Ninja mail worker started.")
        while True:
            close_old_connections()
            try:
                sent, got = engine.tick(sync_every)
                if sent or got:
                    self.stdout.write(f"sent {sent}, received {got}")
            except Exception:
                log.exception("mail worker pass failed")
            if once:
                return
            time.sleep(every)
