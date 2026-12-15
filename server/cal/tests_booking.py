"""The AI agent booking meetings during a call, and its callbacks on the calendar. No network."""
import datetime
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from aicalls.models import AICall
from core.models import Record, User
from phone import dialer as D
from phone.models import DialerCampaign, DialerLead
from voiceai import brain as B
from voiceai import store
from . import booking as BK
from . import providers as CP
from . import sync
from .models import Appointment, CalendarAccount

PHONE = "+19025550142"  # Halifax: the same time zone as the CRM's default


def next_weekday(wd, weeks_ahead=1):
    """A date on weekday wd (0=Mon) at least a few days ahead."""
    d = timezone.localdate() + datetime.timedelta(days=3)
    while d.weekday() != wd:
        d += datetime.timedelta(days=1)
    return d + datetime.timedelta(days=7 * (weeks_ahead - 1))


def at(d, h, m=0):
    return datetime.datetime.combine(d, datetime.time(h, m), tzinfo=timezone.get_current_timezone())


class Base(TestCase):
    def setUp(self):
        self.host = User.objects.create_user("host", email="host@ex.com", password="x" * 12, role="admin", name="Hana Host")
        self.camp = DialerCampaign.objects.create(name="AI", mode="ai", owner=self.host, ai_book=True, ai_book_minutes=30,
                                                  ai_book_start="09:00", ai_book_end="17:00", ai_book_days=[0, 1, 2, 3, 4], ai_book_notice=2)
        Record.objects.create(collection="leads", rid="L1", owner=self.host,
                              data={"name": "Acme Fuel", "contacts": [{"name": "Dana Smith", "phone": PHONE, "email": ""}]})
        self.a = AICall.objects.create(kind="dialer", campaign=self.camp, lead_id="L1", lead_name="Acme Fuel", contact_name="Dana Smith", phone=PHONE)


class OpenTimesTests(Base):
    def test_skips_busy_times_and_keeps_to_hours_and_days(self):
        tue = next_weekday(1)
        Appointment.objects.create(owner=self.host, title="Busy", start=at(tue, 9), end=at(tue, 10))
        times = BK.open_times(self.camp, self.host, PHONE, on_date=tue, n=4)
        self.assertEqual(len(times), 4)
        self.assertEqual(times[0], at(tue, 10))  # 9:00 and 9:30 are taken
        self.assertEqual(times[1], at(tue, 12))  # then the first afternoon time
        tz = timezone.get_current_timezone()
        for t in times:
            lt = t.astimezone(tz)
            self.assertIn(lt.weekday(), [0, 1, 2, 3, 4])
            self.assertTrue(datetime.time(9) <= lt.time() <= datetime.time(16, 30))

    def test_afternoon_only(self):
        tue = next_weekday(1)
        times = BK.open_times(self.camp, self.host, PHONE, on_date=tue, part="afternoon", n=2)
        self.assertTrue(all(t.astimezone(timezone.get_current_timezone()).hour >= 12 for t in times))

    def test_fits(self):
        now = timezone.now()
        self.assertEqual(BK.fits(self.camp, now + datetime.timedelta(minutes=30), PHONE), "That's too soon.")
        sat = next_weekday(5)
        self.assertEqual(BK.fits(self.camp, at(sat, 10), PHONE), "We don't have meetings that day.")
        self.assertEqual(BK.fits(self.camp, at(next_weekday(1), 16, 45), PHONE), "That's outside our meeting hours.")
        self.assertEqual(BK.fits(self.camp, at(next_weekday(1), 11), PHONE), "")


class BookTests(Base):
    def test_books_with_video_invite_task_timeline_and_email(self):
        CalendarAccount.objects.create(user=self.host, provider="google", email="host@ex.com")
        start = at(next_weekday(2), 11)
        ap = BK.book(self.a, start, email="Dana@Acme.com ", notes="Wants fuel card pricing.")
        self.assertEqual((ap.owner, ap.source, ap.video, ap.invite, ap.contact_email), (self.host, "ai", True, True, "dana@acme.com"))
        self.assertEqual(ap.end - ap.start, datetime.timedelta(minutes=30))
        self.assertEqual(ap.title, "Intro call: Acme Fuel")
        self.assertIn("fuel card pricing", ap.description)
        ap.refresh_from_db()
        self.assertTrue(ap.needs_push)
        task = Record.objects.get(collection="tasks", rid=ap.task_rid)
        self.assertIn("Intro call", task.data["text"])
        self.assertTrue(Record.objects.filter(collection="activities", lead_id="L1", data__type="meeting").exists())
        lead = Record.objects.get(collection="leads", rid="L1")
        self.assertEqual(lead.data["contacts"][0]["email"], "dana@acme.com")

    def test_same_time_twice_offers_others(self):
        start = at(next_weekday(2), 11)
        BK.book(self.a, start, email="dana@acme.com")
        with self.assertRaises(BK.BookingError) as e:
            BK.book(self.a, start, email="dana@acme.com")
        self.assertIn("just taken", str(e.exception))
        self.assertIn("start:", str(e.exception))

    def test_needs_an_email(self):
        with self.assertRaises(BK.BookingError) as e:
            BK.book(self.a, at(next_weekday(2), 11), email="")
        self.assertIn("email", str(e.exception))

    def test_no_calendar_uses_the_campaign_link(self):
        self.camp.ai_book_link = "https://zoom.us/j/123"
        self.camp.save()
        ap = BK.book(self.a, at(next_weekday(2), 14), email="dana@acme.com")
        self.assertEqual((ap.video, ap.meet_url), (False, "https://zoom.us/j/123"))

    def test_picked_host(self):
        other = User.objects.create_user("sam", password="x" * 12, role="rep", name="Sam")
        self.camp.ai_book_user = other
        self.camp.save()
        self.assertEqual(BK.host_for(self.camp, "L1"), other)

    def test_turned_off(self):
        self.camp.ai_book = False
        self.camp.save()
        with self.assertRaises(BK.BookingError):
            BK.book(self.a, at(next_weekday(2), 11), email="dana@acme.com")


class ToolTests(Base):
    def test_tools_and_prompt(self):
        names = [t["name"] for t in B.tools([("done", "Done")], False, can_book=True)]
        self.assertIn("find_meeting_times", names)
        self.assertIn("book_meeting", names)
        self.assertNotIn("book_meeting", [t["name"] for t in B.tools([("done", "Done")], False)])
        p = B.system_prompt({"can_book": True, "today": "Monday, December 15, 2026 (2026-12-15)", "email": "dana@acme.com"})
        self.assertIn("find_meeting_times", p)
        self.assertIn("dana@acme.com", p)
        self.assertIn("callback_in_minutes", p)

    def test_setup_offers_booking(self):
        cfg = store.setup(self.a.pk, claim=False)
        self.assertIn("book_meeting", [t["name"] for t in cfg["tools"]])
        self.assertIn("Today is", cfg["system"])

    def test_find_and_book_through_the_store(self):
        ok, msg = store.find_times(self.a.pk, {"date": next_weekday(1).isoformat(), "part_of_day": "morning"})
        self.assertTrue(ok)
        self.assertIn("start: ", msg)
        start = msg.split("start: ")[1].split(")")[0]
        ok, msg = store.book_meeting(self.a.pk, {"start": start, "email": "dana@acme.com"})
        self.assertTrue(ok, msg)
        self.assertIn("Booked", msg)
        self.assertEqual(Appointment.objects.filter(source="ai").count(), 1)

    def test_bad_start(self):
        ok, msg = store.book_meeting(self.a.pk, {"start": "tomorrow at 3", "email": "dana@acme.com"})
        self.assertFalse(ok)

    def test_practice_books_nothing(self):
        AICall.objects.filter(pk=self.a.pk).update(kind="practice")
        ok, msg = store.book_meeting(self.a.pk, {"start": at(next_weekday(2), 11).isoformat(), "email": "dana@acme.com"})
        self.assertTrue(ok)
        self.assertIn("Practice", msg)
        self.assertFalse(Appointment.objects.exists())


class CallbackCalendarTests(Base):
    def setUp(self):
        super().setUp()
        self.dl = DialerLead.objects.create(campaign=self.camp, lead_id="L1", lead_name="Acme Fuel", phone=PHONE, contact_name="Dana Smith")

    def test_off_by_default(self):
        D._ai_task(self.dl, timezone.now() + datetime.timedelta(hours=3))
        self.assertFalse(Appointment.objects.exists())

    def test_on_calendar_linked_to_the_ai_task(self):
        self.camp.ai_callback_calendar = True
        self.camp.save()
        self.dl.refresh_from_db()
        when = timezone.now() + datetime.timedelta(hours=3)
        D._ai_task(self.dl, when)
        ap = Appointment.objects.get()
        task = Record.objects.get(collection="tasks", rid=ap.task_rid)
        self.assertTrue(task.data["ai"])
        self.assertEqual((ap.start, ap.remind, ap.status), (when, False, "scheduled"))
        sync.sync_task(ap)  # must leave the AI's task alone
        task.refresh_from_db()
        self.assertEqual(task.data["owner"], "ai")
        # rescheduled: the old entry is cancelled, a new one made
        D._ai_task(self.dl, when + datetime.timedelta(hours=1))
        ap.refresh_from_db()
        self.assertEqual(ap.status, "cancelled")
        new = Appointment.objects.get(status="scheduled")
        # the AI calls back: done
        D.close_ai_tasks(self.dl, "AI called back: Interested")
        new.refresh_from_db()
        self.assertEqual(new.status, "done")


class VideoLinkTests(Base):
    def test_google_asks_for_meet_and_sends_invites(self):
        acct = CalendarAccount.objects.create(user=self.host, provider="google", email="host@ex.com")
        ap = Appointment.objects.create(owner=self.host, title="Intro", start=at(next_weekday(2), 11), end=at(next_weekday(2), 11, 30),
                                        contact_email="dana@acme.com", video=True, invite=True, source="ai")
        g = CP.get(acct)
        self.assertIn("conferenceData", g.body(ap))
        resp = mock.Mock(status_code=200, json=lambda: {"id": "ev1", "etag": "e1", "hangoutLink": "https://meet.google.com/abc"})
        with mock.patch.object(CP, "_http", return_value=resp) as h, mock.patch.object(type(g), "headers", return_value={}):
            out = g.push(ap, {})
        self.assertEqual(out["meet_url"], "https://meet.google.com/abc")
        url = h.call_args[0][1]
        self.assertIn("sendUpdates=all", url)
        self.assertIn("conferenceDataVersion=1", url)

    def test_push_saves_the_link(self):
        CalendarAccount.objects.create(user=self.host, provider="google", email="host@ex.com")
        ap = Appointment.objects.create(owner=self.host, title="Intro", start=at(next_weekday(2), 11), end=at(next_weekday(2), 11, 30),
                                        video=True, invite=True, source="ai")
        fake = mock.Mock()
        fake.push.return_value = {"id": "ev1", "etag": "e1", "meet_url": "https://meet.google.com/abc"}
        with mock.patch.object(CP, "get", return_value=fake):
            sync.push(ap)
        ap.refresh_from_db()
        self.assertEqual(ap.meet_url, "https://meet.google.com/abc")
        self.assertNotIn("meet_url", list(ap.ext.values())[0])

    def test_microsoft_asks_for_teams(self):
        acct = CalendarAccount.objects.create(user=self.host, provider="microsoft", email="host@ex.com")
        ap = Appointment(owner=self.host, title="Intro", start=at(next_weekday(2), 11), end=at(next_weekday(2), 11, 30), video=True)
        b = CP.get(acct).body(ap)
        self.assertTrue(b["isOnlineMeeting"])


class SettingsTests(TestCase):
    def test_checks(self):
        from phone.views import _check_booking
        self.assertIsNotNone(_check_booking({"ai_book_start": "9am"}))
        self.assertIsNotNone(_check_booking({"ai_book_start": "17:00", "ai_book_end": "09:00"}))
        self.assertIsNotNone(_check_booking({"ai_book_days": []}))
        self.assertIsNotNone(_check_booking({"ai_book_link": "zoom.us/j/1"}))
        d = {"ai_book_days": ["4", 1, 9], "ai_book_start": "09:00", "ai_book_end": "17:00", "ai_book_minutes": 45}
        self.assertIsNone(_check_booking(d))
        self.assertEqual(d["ai_book_days"], [1, 4])
