import datetime
import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

from phone import dialer as D
from phone import providers as P
from phone import services as S
from phone.models import Call, PhoneProvider, PhoneSettings, Sms

log = logging.getLogger("phone")


def send_queued(per_minute):
    """Send queued bulk texts, spread out to per_minute."""
    n = max(1, per_minute // 12)  # this runs every 5 seconds
    for m in Sms.objects.filter(status="queued", direction="out").select_related("provider", "user").order_by("at")[:n]:
        Sms.objects.filter(pk=m.pk, status="queued").update(status="sending")
        S.deliver_sms(m)


def auto_log():
    """Calls with a lead that nobody wrote up within 10 minutes go on the timeline anyway."""
    cut = timezone.now() - datetime.timedelta(minutes=10)
    for c in Call.objects.filter(logged=False, kind__in=["manual", "inbound"], ended_at__lt=cut).exclude(lead_id="")[:50]:
        who = c.contact_name or S.pretty(c.to_number if c.direction == "out" else c.from_number)
        mins = f" ({c.duration // 60}:{c.duration % 60:02d})" if c.duration else ""
        outcome = c.disposition or ("Connected" if c.answered_at else c.get_status_display())
        S.log_activity(c.lead_id, "call", ("Call from " if c.direction == "in" else "Call to ") + who + mins + (f"\n{c.notes}" if c.notes else ""),
                       outcome, user=c.user, extra={"callId": c.pk, **({"recording": True} if c.recording_url else {})},
                       touch=bool(c.answered_at))
        Call.objects.filter(pk=c.pk).update(logged=True)


def voipms_poll():
    for p in PhoneProvider.objects.filter(kind="voipms", enabled=True):
        since = timezone.now() - datetime.timedelta(days=1)
        try:
            for m in P.get(p).fetch_sms(since):
                S.receive_sms(p, m["from"], m["to"], m["body"], sid=m["sid"])
        except P.ProviderError as e:
            if p.last_error != str(e):
                PhoneProvider.objects.filter(pk=p.pk).update(last_error=str(e)[:500])
        try:
            for r in P.get(p).fetch_calls(timezone.now() - datetime.timedelta(hours=6)):
                if Call.objects.filter(sid=r["sid"]).exists():
                    continue
                frm, to = S.norm(r["from"].split("<")[-1].rstrip(">")), S.norm(r["to"])
                mine = {n for n in p.numbers.values_list("number", flat=True)}
                direction = "in" if to in mine else "out"
                other = frm if direction == "in" else to
                lid, name, contact = S.match_lead(other)
                st = {"answered": "completed", "no answer": "no-answer", "busy": "busy", "failed": "failed"}.get(r["status"], "completed")
                Call.objects.create(provider=p, sid=r["sid"], direction=direction, kind="inbound" if direction == "in" else "manual",
                                    from_number=frm, to_number=to, lead_id=lid, lead_name=name, contact_name=contact, status=st,
                                    duration=r["duration"], ended_at=timezone.now(), answered_at=timezone.now() if st == "completed" else None,
                                    meta={"voipms": r.get("description", "")}, logged=not lid)
        except P.ProviderError:
            pass


class Command(BaseCommand):
    help = "Runs the dialer (every second), sends queued texts, and checks voip.ms for texts and call history."

    def add_arguments(self, p):
        p.add_argument("--once", action="store_true")

    def handle(self, *a, once=False, **kw):
        self.stdout.write("CRM Ninja phone & dialer worker started.")
        last = {"beat": 0, "sms": 0, "poll": 0, "log": 0}
        while True:
            close_old_connections()
            t = time.time()
            try:
                D.tick()
            except Exception:
                log.exception("dialer tick failed")
            try:
                s = PhoneSettings.load()
                if t - last["beat"] > 10:
                    PhoneSettings.objects.filter(pk=s.pk).update(worker_seen=timezone.now())
                    last["beat"] = t
                if t - last["sms"] > 5:
                    send_queued(s.sms_per_minute or 30)
                    last["sms"] = t
                if t - last["log"] > 60:
                    auto_log()
                    last["log"] = t
                if t - last["poll"] > 120:
                    voipms_poll()
                    last["poll"] = t
            except Exception:
                log.exception("phone worker pass failed")
            if once:
                return
            time.sleep(max(0.2, 1 - (time.time() - t)))
