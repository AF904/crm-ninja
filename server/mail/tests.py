"""Round 2: shared mailboxes, AI follow-up emails (Emails to Review), AI call-back tasks."""
import datetime
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from aicalls.models import AICall, AISettings
from core.models import Record, Team, User
from mail import aifollow
from mail.models import MailAccount, Message, Suppression, Template
from phone import dialer as D
from phone.models import Call, DialerCampaign, DialerLead, PhoneProvider


class SharedMailboxTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role="owner")
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.other = User.objects.create_user("oth", password="x", role="rep")
        self.box = MailAccount.objects.create(user=self.owner, provider="other", email="service@example.com", label="Service")
        self.c = APIClient()

    def accounts(self, u):
        self.c.force_authenticate(u)
        return {a["email"] for a in self.c.get("/api/mail/meta").json()["accounts"]}

    def test_grant_to_a_person(self):
        self.assertNotIn("service@example.com", self.accounts(self.rep))
        self.c.force_authenticate(self.owner)
        r = self.c.put(f"/api/mail/accounts/{self.box.pk}", {"provider": "other", "smtp_host": "smtp.example.com", "imap_host": "imap.example.com", "email": "service@example.com", "share_users": [str(self.rep.pk)]}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        self.assertIn("service@example.com", self.accounts(self.rep))
        self.assertNotIn("service@example.com", self.accounts(self.other))

    def test_grant_to_a_team(self):
        t = Team.objects.create(name="Support")
        t.members.add(self.other)
        self.box.share_teams.add(t)
        self.assertIn("service@example.com", self.accounts(self.other))
        self.assertNotIn("service@example.com", self.accounts(self.rep))

    def test_reps_cannot_grant(self):
        mine = MailAccount.objects.create(user=self.rep, provider="other", email="rep@example.com")
        self.c.force_authenticate(self.rep)
        self.c.put(f"/api/mail/accounts/{mine.pk}", {"provider": "other", "smtp_host": "smtp.example.com", "imap_host": "imap.example.com", "email": "rep@example.com", "share_users": [str(self.other.pk)]}, format="json")
        self.assertFalse(mine.share_users.exists())


class EmailOpenedTests(TestCase):
    """Opening a tracked email puts the open time on the lead's timeline entry (Email Opened column)."""

    def test_open_is_stamped_on_the_activity(self):
        from mail import engine
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme"})
        m = Message.objects.create(lead_id="L1", direction="out", subject="Hi", folder="sent")
        engine.log_activity(m, "Sent")
        self.assertNotIn("openedAt", Record.objects.get(collection="activities", rid=f"em{m.pk}").data)
        self.client.get(f"/e/o/{m.token}.gif")
        data = Record.objects.get(collection="activities", rid=f"em{m.pk}").data
        self.assertTrue(data["openedAt"])
        self.assertEqual(data["firstOpenedAt"], data["openedAt"])
        m.refresh_from_db()
        self.assertEqual(m.opens, 1)

    def test_open_without_a_lead_is_fine(self):
        m = Message.objects.create(direction="out", subject="Hi", folder="sent")
        self.assertEqual(self.client.get(f"/e/o/{m.token}.gif").status_code, 200)


class AIFollowUpTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role="owner")
        self.rep = User.objects.create_user("rep", password="x", role="rep", first_name="Luke")
        self.stranger = User.objects.create_user("str", password="x", role="rep")
        self.box = MailAccount.objects.create(user=self.rep, provider="other", email="luke@example.com", from_name="Luke")
        self.tpl = Template.objects.create(name="After call", subject="Nice talking, {{contact.first_name}}",
                                           html="<p>Hi {{contact.first_name}}, as promised…</p>", files=[{"name": "a.pdf", "path": "x/a.pdf"}])
        p = PhoneProvider.objects.create(name="Twilio", kind="twilio", account="AC" + "0" * 32)
        self.camp = DialerCampaign.objects.create(name="AI", mode="ai", provider=p, owner=self.owner, calling_hours=False,
                                                  ai_email_tpl=self.tpl.pk, ai_email_mode="review")
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme Fuel", "owner": str(self.rep.pk), "contacts": [
            {"name": "Dana Smith", "phone": "+19025550142", "email": "dana@acme.test"}]})
        s = AISettings.load()
        s.anthropic_api_key = "sk-ant-test-0000000000"
        s.save()
        self.c = APIClient()

    def call(self, outcome="interested"):
        dl = DialerLead.objects.create(campaign=self.camp, lead_id=f"Q{DialerLead.objects.count()}", lead_name="Acme Fuel", phone="+19025550142", contact_name="Dana Smith")
        call = Call.objects.create(provider=self.camp.provider, kind="dialer", campaign=self.camp, dialer_lead=dl, to_number=dl.phone, lead_id="L1")
        return AICall.objects.create(kind="dialer", call=call, campaign=self.camp, lead_id="L1", phone="+19025550142", contact_name="Dana Smith",
                                     outcome=outcome, outcome_name=outcome, summary="Wants pricing for 12 trucks.",
                                     transcript=[{"who": "ai", "text": "Hi Dana"}, {"who": "caller", "text": "Send me pricing for 12 trucks"}],
                                     answered_at=timezone.now())

    def test_queue_and_write_with_ai(self):
        m = aifollow.queue(self.call())
        self.assertEqual((m.folder, m.ai_state, m.to, m.account_id), ("review", "writing", ["dana@acme.test"], self.box.pk))
        self.assertIsNone(aifollow.queue(AICall.objects.get(pk=m.ai_call)))  # once per call
        with mock.patch.object(aifollow, "ask_claude", return_value=("Pricing for your 12 trucks", "<p>Hi Dana, here is pricing for 12 trucks.</p>")) as ask:
            self.assertEqual(aifollow.process(), 1)
        subject, html = ask.call_args[0][1], ask.call_args[0][2]
        self.assertEqual(subject, "Nice talking, Dana")  # merge fields filled before the AI sees it
        self.assertIn("Hi Dana", html)
        m.refresh_from_db()
        self.assertEqual((m.folder, m.ai_state, m.subject, m.error), ("review", "ready", "Pricing for your 12 trucks", ""))
        self.assertEqual(m.files[0]["name"], "a.pdf")

    def test_ai_failure_keeps_plain_template(self):
        m = aifollow.queue(self.call())
        with mock.patch.object(aifollow, "ask_claude", side_effect=RuntimeError("boom")):
            aifollow.process()
        m.refresh_from_db()
        self.assertEqual((m.folder, m.ai_state, m.subject), ("review", "error", "Nice talking, Dana"))
        self.assertIn("plain template", m.error)

    def test_review_off_sends_straight_away(self):
        self.camp.ai_email_mode = "auto"
        self.camp.save()
        m = aifollow.queue(self.call())
        with mock.patch.object(aifollow, "ask_claude", return_value=("S", "<p>B</p>")):
            aifollow.process()
        m.refresh_from_db()
        self.assertEqual(m.folder, "outbox")

    def test_outcome_filter_and_dnc(self):
        self.camp.ai_email_outcomes = ["interested"]
        self.camp.save()
        self.assertIsNone(aifollow.queue(self.call("not_interested")))
        self.assertIsNotNone(aifollow.queue(self.call("interested")))
        self.camp.ai_email_outcomes = []
        self.camp.save()
        self.assertIsNone(aifollow.queue(self.call("dnc")))

    def test_review_api(self):
        a, b = aifollow.queue(self.call()), aifollow.queue(self.call())
        Message.objects.filter(pk__in=[a.pk, b.pk]).update(ai_state="ready")
        self.c.force_authenticate(self.stranger)
        self.assertEqual(self.c.get("/api/mail/review").json()["count"], 0)
        self.assertEqual(self.c.post("/api/mail/review", {"action": "approve", "all": True}, format="json").json()["count"], 0)
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.get("/api/mail/review").json()["count"], 2)
        r = self.c.get("/api/mail/threads?folder=review").json()
        self.assertEqual(r["total"], 2)
        self.assertEqual(self.c.post("/api/mail/review", {"action": "approve", "ids": [a.pk]}, format="json").json()["count"], 1)
        self.assertEqual(Message.objects.get(pk=a.pk).folder, "outbox")
        self.c.post("/api/mail/review", {"action": "discard", "ids": [b.pk]}, format="json")
        self.assertEqual(Message.objects.get(pk=b.pk).folder, "trash")

    def test_still_writing_is_not_sent(self):
        a = aifollow.queue(self.call())
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post("/api/mail/review", {"action": "approve", "all": True}, format="json").json()["count"], 0)
        self.assertEqual(Message.objects.get(pk=a.pk).folder, "review")

    def test_edit_and_send_from_review(self):
        a = aifollow.queue(self.call())
        Message.objects.filter(pk=a.pk).update(ai_state="ready")
        self.c.force_authenticate(self.rep)
        with mock.patch("mail.engine.deliver", return_value=True):
            r = self.c.post("/api/mail/send", {"draft_id": a.pk, "account": self.box.pk, "to": "dana@acme.test", "subject": "Edited",
                                               "html": "<p>x</p>", "draft": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        a.refresh_from_db()
        self.assertEqual((a.folder, a.subject), ("review", "Edited"))  # saving keeps it in review


class AICallbackTaskTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role="owner")
        p = PhoneProvider.objects.create(name="Twilio", kind="twilio", account="AC" + "0" * 32)
        self.camp = DialerCampaign.objects.create(name="AI", mode="ai", provider=p, owner=self.owner, calling_hours=False, ai_consent_only=False,
                                                  dispositions=[{"k": "cb", "n": "Call back", "callback": True}, {"k": "done", "n": "Done", "done": True}])
        self.dl = DialerLead.objects.create(campaign=self.camp, lead_id="L1", lead_name="Acme", phone="+19025550142", contact_name="Dana")

    def dispose(self, key, at=None):
        call = Call.objects.create(provider=self.camp.provider, kind="dialer", campaign=self.camp, dialer_lead=self.dl, to_number=self.dl.phone, lead_id="L1")
        D.ai_dispose(call, key, "note", at)

    def test_callback_becomes_an_ai_task_and_closes_when_called(self):
        at = timezone.now() + datetime.timedelta(hours=3)
        self.dispose("cb", at)
        self.dl.refresh_from_db()
        self.assertEqual((self.dl.status, self.dl.callback_user), ("callback", None))
        t = Record.objects.get(collection="tasks", lead_id="L1")
        self.assertEqual((t.data["owner"], t.data["done"], t.data["dialerLead"]), ("ai", False, self.dl.pk))
        self.assertIn("AI agent calls back", t.data["text"])
        # due: the dialer picks it (callbacks first)
        DialerLead.objects.filter(pk=self.dl.pk).update(next_at=timezone.now() - datetime.timedelta(minutes=1))
        self.assertEqual([x.pk for x in D.due_leads(self.camp, 5)], [self.dl.pk])
        self.dispose("done")
        t.refresh_from_db()
        self.assertTrue(t.data["done"])
        self.assertIn("Done", t.data["result"])

    def test_rescheduling_keeps_one_open_task(self):
        self.dispose("cb", timezone.now() + datetime.timedelta(hours=1))
        self.dispose("cb", timezone.now() + datetime.timedelta(hours=2))
        self.assertEqual(Record.objects.filter(collection="tasks", lead_id="L1", data__done=False).count(), 1)


class AfterCallTests(AIFollowUpTests):
    """What the AI finds out on the call, the writing styles, and drafts from test calls."""

    def finish(self, a):
        from voiceai import store
        AICall.objects.filter(pk=a.pk).update(ended_at=None)
        store.finish(a.pk, outcome=a.outcome or "", summary=a.summary)
        return AICall.objects.get(pk=a.pk)

    def no_email_lead(self):
        Record.objects.filter(rid="L1").update(data={"name": "Acme Fuel", "owner": str(self.rep.pk), "contacts": [
            {"name": "Dana Smith", "phone": "+19025550142"}]})

    def test_email_given_on_the_call_is_saved_and_used(self):
        self.no_email_lead()
        a = self.call()
        a = self.finish(a)
        self.assertEqual(a.collect_state, "pending")
        m = Message.objects.get(ai_call=a.pk)
        self.assertEqual(m.to, [])
        found = {"email_address": "Dana@Acme.test", "best_time_to_call_back": "Tuesday morning", "decision_maker": ""}
        with mock.patch.object(aifollow, "ask_collect", return_value=found), \
                mock.patch.object(aifollow, "ask_claude", return_value=("Pricing", "<p>Hi Dana</p>")) as ask:
            aifollow.process()
        a.refresh_from_db()
        self.assertEqual(a.collect_state, "done")
        self.assertEqual(set(a.collected), {"email_address", "best_time_to_call_back"})
        lead = Record.objects.get(rid="L1").data
        self.assertEqual(lead["contacts"][0]["email"], "dana@acme.test")
        self.assertEqual(lead["custom"]["ai_best_time_to_call_back"], "Tuesday morning")
        self.assertTrue(Record.objects.filter(collection="activities", lead_id="L1", data__type="note").exists())
        m.refresh_from_db()
        self.assertEqual((m.to, m.ai_state, m.folder), (["dana@acme.test"], "ready", "review"))
        self.assertEqual(ask.call_args.kwargs["style"], "adapt")

    def test_no_address_anywhere_stays_for_a_person(self):
        self.no_email_lead()
        a = self.finish(self.call())
        with mock.patch.object(aifollow, "ask_collect", return_value={"email_address": "", "best_time_to_call_back": "", "decision_maker": ""}), \
                mock.patch.object(aifollow, "ask_claude", return_value=("S", "<p>B</p>")):
            aifollow.process()
        m = Message.objects.get(ai_call=a.pk)
        self.assertEqual((m.folder, m.ai_state), ("review", "error"))
        self.assertIn("No email address", m.error)
        self.assertEqual(aifollow.approve(Message.objects.filter(pk=m.pk)), 0)

    def test_free_style_without_a_template(self):
        self.camp.ai_email_tpl, self.camp.ai_email_style, self.camp.ai_email_brief = None, "free", "Offer a demo"
        self.camp.save()
        m = aifollow.queue(self.call())
        with mock.patch.object(aifollow, "ask_claude", return_value=("Demo?", "<p>Hi Dana, want a demo?</p>")) as ask:
            aifollow.process()
        m.refresh_from_db()
        self.assertEqual((m.ai_state, m.subject), ("ready", "Demo?"))
        self.assertEqual(ask.call_args.kwargs["brief"], "Offer a demo")

    def test_off_means_no_email(self):
        self.camp.ai_email_mode = "off"
        self.camp.save()
        self.assertIsNone(aifollow.queue(self.call()))

    def test_test_call_makes_a_draft_to_the_tester(self):
        self.camp.ai_email_mode = "auto"
        self.camp.save()
        call = Call.objects.create(provider=self.camp.provider, kind="ai", to_number="+18585550000")
        a = AICall.objects.create(kind="test", call=call, campaign=self.camp, user=self.rep, phone="+18585550000",
                                  transcript=[{"who": "caller", "text": "hi"}], answered_at=timezone.now())
        a = self.finish(a)
        with mock.patch.object(aifollow, "ask_collect", return_value={"email_address": "", "best_time_to_call_back": "", "decision_maker": ""}), \
                mock.patch.object(aifollow, "ask_claude", return_value=("Hello", "<p>B</p>")):
            aifollow.process()
        m = Message.objects.get(ai_call=a.pk)
        self.assertEqual((m.folder, m.to, m.subject), ("review", ["luke@example.com"], "[Test] Hello"))  # never sent on its own

    def test_settings_api(self):
        self.c.force_authenticate(self.owner)
        url = f"/api/dialer/campaigns/{self.camp.pk}"
        r = self.c.patch(url, {"ai_email_mode": "review", "ai_email_style": "fill", "ai_email_tpl": None}, format="json")
        self.assertEqual(r.status_code, 400)  # a template is needed unless it writes freely
        r = self.c.patch(url, {"ai_email_mode": "auto", "ai_email_style": "free", "ai_email_tpl": None, "ai_email_brief": "Be brief",
                               "ai_collect": [{"n": "Email address", "ask": True}, {"n": " "}, {"n": "Fleet size", "ask": False}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.camp.refresh_from_db()
        self.assertEqual(self.camp.ai_collect, [{"n": "Email address", "ask": True}, {"n": "Fleet size", "ask": False}])
        self.assertFalse(self.camp.ai_email_review)

    def test_call_prompt_asks_for_it(self):
        from voiceai import brain
        p = brain.system_prompt({"ask_for": ["Email address"], "max_minutes": 3})
        self.assertIn("find out: Email address", p)


class CampaignScheduleTests(TestCase):
    """Blasts: a stop date the sender enforces, and "Send once now" that skips the schedule."""

    def setUp(self):
        from mail.models import Campaign, MailSettings
        self.owner = User.objects.create_user("boss", password="x", role="owner")
        self.box = MailAccount.objects.create(user=self.owner, provider="other", email="boss@example.com", daily_limit=1000)
        s = MailSettings.get()
        s.mailing_address = "1 Main St"
        s.save()
        for i in range(5):
            Record.objects.create(collection="leads", rid=f"L{i}", data={"name": f"Lead {i}", "owner": str(self.owner.pk),
                                                                         "contacts": [{"name": "Pat", "email": f"p{i}@example.com"}]})
        self.c = APIClient()
        self.c.force_authenticate(self.owner)
        self.Campaign = Campaign

    def make(self, **kw):
        body = {"name": "Gas stations", "kind": "blast", "account": self.box.pk,
                "steps": [{"subject": "Hi {{first_name}}", "html": "<p>Hello</p>"}], **kw}
        cid = self.c.post("/api/mail/campaigns", body, format="json").json()["id"]
        r = self.c.post(f"/api/mail/campaigns/{cid}/enroll", {"lead_ids": [f"L{i}" for i in range(5)]}, format="json")
        self.assertEqual(r.json()["added"], 5, r.content)
        return self.Campaign.objects.get(pk=cid)

    def start(self, c):
        return self.c.post(f"/api/mail/campaigns/{c.pk}/action", {"action": "start"}, format="json")

    def test_stop_date_is_saved_and_returned(self):
        stop = (timezone.now() + datetime.timedelta(days=2)).replace(microsecond=0)
        c = self.make(stop_at=stop.isoformat())
        self.assertEqual(c.stop_at, stop)
        got = self.c.get(f"/api/mail/campaigns/{c.pk}").json()
        self.assertTrue(got["stop_at"])
        self.assertEqual(got["send_mode"], "schedule")

    def test_sender_stops_after_the_stop_date(self):
        from mail import engine
        c = self.make(per_hour=2, stop_at=(timezone.now() + datetime.timedelta(hours=1)).isoformat())
        self.assertEqual(self.start(c).status_code, 200)
        engine.process_campaigns()
        self.assertEqual(Message.objects.filter(campaign=c, folder="outbox").count(), 2)
        # The stop date passes before the queued mail goes out.
        self.Campaign.objects.filter(pk=c.pk).update(stop_at=timezone.now() - datetime.timedelta(minutes=1))
        with mock.patch("mail.engine.providers.send") as send:
            engine.tick(sync_every=10 ** 9)
        send.assert_not_called()
        c.refresh_from_db()
        self.assertEqual(c.status, "ended")
        self.assertFalse(Message.objects.filter(campaign=c, folder__in=["outbox", "scheduled"]).exists())
        self.assertEqual(c.enrollments.filter(status="stopped", note=engine.STOP_NOTE).count(), 5)
        self.assertEqual(self.c.get(f"/api/mail/campaigns/{c.pk}").json()["status"], "ended")

    def test_outbox_drops_mail_of_a_campaign_past_its_stop_date(self):
        from mail import engine
        c = self.make(stop_at=(timezone.now() + datetime.timedelta(hours=1)).isoformat())
        self.start(c)
        engine.process_campaigns()
        self.Campaign.objects.filter(pk=c.pk).update(stop_at=timezone.now() - datetime.timedelta(seconds=1))
        with mock.patch("mail.engine.providers.send") as send:
            self.assertEqual(engine.process_outbox(), 0)
        send.assert_not_called()
        c.refresh_from_db()
        self.assertEqual(c.status, "ended")

    def test_paused_campaign_ends_at_its_stop_date_and_cannot_resume(self):
        from mail import engine
        c = self.make(stop_at=(timezone.now() + datetime.timedelta(hours=1)).isoformat())
        self.start(c)
        self.c.post(f"/api/mail/campaigns/{c.pk}/action", {"action": "pause"}, format="json")
        self.Campaign.objects.filter(pk=c.pk).update(stop_at=timezone.now() - datetime.timedelta(minutes=1))
        engine.process_campaigns()
        c.refresh_from_db()
        self.assertEqual(c.status, "ended")
        self.assertEqual(self.start(c).status_code, 400)  # stop date still in the past

    def test_starting_after_the_stop_date_is_refused(self):
        c = self.make(stop_at=(timezone.now() - datetime.timedelta(hours=1)).isoformat())
        r = self.start(c)
        self.assertEqual(r.status_code, 400)
        self.assertIn("stop date", r.json()["detail"].lower())

    def test_restart_with_a_later_stop_date_picks_up_the_rest(self):
        from mail import engine
        c = self.make(stop_at=(timezone.now() + datetime.timedelta(hours=1)).isoformat())
        self.start(c)
        self.Campaign.objects.filter(pk=c.pk).update(stop_at=timezone.now() - datetime.timedelta(minutes=1))
        engine.process_campaigns()
        self.c.put(f"/api/mail/campaigns/{c.pk}", {"stop_at": (timezone.now() + datetime.timedelta(days=1)).isoformat()}, format="json")
        self.assertEqual(self.start(c).status_code, 200)
        self.assertEqual(c.enrollments.filter(status="active").count(), 5)

    def test_send_once_now_ignores_the_schedule(self):
        from mail import engine
        # A start next week, no day or hour allowed right now, a tiny hourly cap and a stop date already passed:
        # "Send once now" ignores all of it.
        now = timezone.localtime()
        other_day = (now.weekday() + 3) % 7
        c = self.make(send_mode="now", per_hour=1, send_days=[other_day],
                      send_from_hour=(now.hour + 2) % 22, send_to_hour=(now.hour + 2) % 22 + 1,
                      start_at=(timezone.now() + datetime.timedelta(days=7)).isoformat(),
                      stop_at=(timezone.now() - datetime.timedelta(days=1)).isoformat())
        self.assertEqual(c.send_mode, "now")
        r = self.start(c)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "running")
        with mock.patch("mail.engine.providers.send", return_value="<id@x>") as send:
            engine.tick(sync_every=10 ** 9)
        self.assertEqual(send.call_count, 5)
        c.refresh_from_db()
        engine.process_campaigns()
        c.refresh_from_db()
        self.assertEqual(c.status, "done")

    def test_send_now_again_sends_to_the_whole_list_again(self):
        from mail import engine
        c = self.make(send_mode="now")
        self.start(c)
        with mock.patch("mail.engine.providers.send", return_value="<id@x>"):
            engine.tick(sync_every=10 ** 9)
        engine.process_campaigns()
        c.refresh_from_db()
        self.assertEqual(c.status, "done")
        c.enrollments.filter(email="p0@example.com").update(status="replied")
        Suppression.objects.create(email="p1@example.com", reason="manual")
        stats = self.c.get(f"/api/mail/campaigns/{c.pk}").json()["stats"]
        self.assertEqual((stats["recipients"], stats["will_get"]), (5, 4))  # the popup's count
        # Pressing it again used to say "sending" and send nothing. Now it goes to the list again.
        r = self.start(c)
        self.assertEqual(r.status_code, 200, r.content)
        with mock.patch("mail.engine.providers.send", return_value="<id2@x>") as send:
            engine.tick(sync_every=10 ** 9)
        self.assertEqual(send.call_count, 4)  # the one on the do-not-email list is left out; the one who replied gets it too
        again = Message.objects.filter(campaign=c, folder="sent").order_by("-id").first()
        self.assertFalse(again.in_reply_to)  # a fresh email, not a reply in the old thread

    def test_blast_again_goes_to_everyone_including_people_added_since(self):
        from mail import engine
        c = self.make(send_mode="now")
        self.start(c)
        with mock.patch("mail.engine.providers.send", return_value="<id@x>"):
            engine.tick(sync_every=10 ** 9)
        engine.process_campaigns()
        c.refresh_from_db()
        self.assertEqual(c.status, "done")
        # Two leads join after the first send. Starting it again used to email only those two.
        for i in (5, 6):
            Record.objects.create(collection="leads", rid=f"L{i}", data={"name": f"Lead {i}", "owner": str(self.owner.pk),
                                                                         "contacts": [{"name": "Pat", "email": f"p{i}@example.com"}]})
        self.c.post(f"/api/mail/campaigns/{c.pk}/enroll", {"lead_ids": ["L5", "L6"]}, format="json")
        c.enrollments.filter(email="p0@example.com").update(status="replied")
        stats = self.c.get(f"/api/mail/campaigns/{c.pk}").json()["stats"]
        self.assertEqual((stats["recipients"], stats["will_get"]), (7, 7))  # the one who replied is in
        self.assertEqual(self.start(c).status_code, 200)
        with mock.patch("mail.engine.providers.send", return_value="<id2@x>") as send:
            engine.tick(sync_every=10 ** 9)
        self.assertEqual(send.call_count, 7)

    def test_schedule_mode_still_keeps_to_its_window(self):
        from mail import engine
        now = timezone.localtime()
        c = self.make(send_days=[(now.weekday() + 3) % 7])
        self.start(c)
        engine.process_campaigns()
        self.assertFalse(Message.objects.filter(campaign=c).exists())

    def test_drips_always_use_the_schedule(self):
        r = self.c.post("/api/mail/campaigns", {"name": "Drip", "kind": "drip", "send_mode": "now",
                                                "steps": [{"subject": "a", "html": "<p>a</p>"}]}, format="json")
        self.assertEqual(r.json()["send_mode"], "schedule")


class CampaignTemplateCopyTests(TestCase):
    """A step can use the template as it is, or an edited copy of it that only this campaign sends."""
    make, start = CampaignScheduleTests.make, CampaignScheduleTests.start

    def setUp(self):
        CampaignScheduleTests.setUp(self)
        self.tpl = Template.objects.create(name="LCR", subject="Lower fees for {{lead.name}}",
                                           html="<p>Hi {{contact.first_name}}, template body</p>", owner=self.owner)

    def sent(self, step):
        from mail import engine
        c = self.make(send_mode="now", steps=[step])
        self.assertEqual(self.start(c).status_code, 200)
        self.tpl.subject, self.tpl.html = "Changed later", "<p>Template changed later</p>"
        self.tpl.save()
        engine.process_campaigns()
        return Message.objects.filter(campaign=c).order_by("id").first()

    def test_plain_template_step_sends_the_template_as_it_is_now(self):
        m = self.sent({"template_id": self.tpl.pk, "subject": "", "html": ""})
        self.assertEqual(m.subject, "Changed later")
        self.assertIn("Template changed later", m.html)

    def test_edited_copy_is_sent_instead_of_the_template(self):
        m = self.sent({"template_id": self.tpl.pk, "copy": True, "subject": "Quick one, {{contact.first_name}}",
                       "html": "<p>Hey {{contact.first_name}}, my own words</p>"})
        self.assertEqual(m.subject, "Quick one, Pat")
        self.assertIn("Hey Pat, my own words", m.html)
        self.assertNotIn("Template changed later", m.html)

    def test_copy_with_template_subject_left_empty_follows_the_template_subject(self):
        m = self.sent({"template_id": self.tpl.pk, "copy": True, "subject": "", "html": "<p>Edited body</p>"})
        self.assertEqual(m.subject, "Changed later")
        self.assertIn("Edited body", m.html)

    def test_copy_is_stored_with_the_campaign(self):
        step = {"template_id": self.tpl.pk, "copy": True, "subject": "S", "html": "<p>B</p>"}
        c = self.make(steps=[step])
        got = self.c.get(f"/api/mail/campaigns/{c.pk}").json()["steps"][0]
        self.assertEqual((got["copy"], got["html"], got["template_id"]), (True, "<p>B</p>", self.tpl.pk))


class StepSignatureTests(TestCase):
    """Blasts and drips: "Include signature" on each email adds the signature of the address it sends from."""
    make, start = CampaignScheduleTests.make, CampaignScheduleTests.start

    def setUp(self):
        CampaignScheduleTests.setUp(self)
        self.box.signature = "<b>Boss</b> · Billerbolt"
        self.box.save()

    def sent(self, step, account=None):
        from mail import engine
        c = self.make(send_mode="now", steps=[step], account=(account or self.box).pk)
        self.assertEqual(self.start(c).status_code, 200)
        engine.process_campaigns()
        return Message.objects.filter(campaign=c).order_by("id").first()

    def test_on_adds_the_sending_address_signature(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "signature": True})
        self.assertIn("<b>Boss</b> · Billerbolt", m.html)
        self.assertLess(m.html.index("Hello"), m.html.index("Boss"))
        self.assertLess(m.html.index("Boss"), m.html.index("1 Main St"))  # above the bulk footer

    def test_off_or_missing_adds_nothing(self):
        self.assertNotIn("Billerbolt", self.sent({"subject": "Hi", "html": "<p>Hello</p>", "signature": False}).html)
        self.assertNotIn("Billerbolt", self.sent({"subject": "Hi", "html": "<p>Hello</p>"}).html)

    def test_follows_the_from_address(self):
        other = MailAccount.objects.create(user=self.owner, provider="other", email="adam@zfc.example", daily_limit=1000,
                                           signature="ZFC signature")
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "signature": True}, account=other)
        self.assertIn("ZFC signature", m.html)
        self.assertNotIn("Billerbolt", m.html)

    def test_not_added_twice_when_the_email_places_it(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>{{user.signature}}", "signature": True})
        self.assertEqual(m.html.count("Billerbolt"), 1)

    def test_goes_inside_a_built_template_above_the_footer_mark(self):
        m = self.sent({"subject": "Hi", "html": "<table><tr><td><p>Hello</p><!--crm-footer--></td></tr></table>", "signature": True})
        self.assertLess(m.html.index("Billerbolt"), m.html.index("</td>"))

    def test_preview_shows_it(self):
        r = self.c.post("/api/mail/preview", {"html": "<p>Hello</p>", "account": self.box.pk, "signature": True}, format="json")
        self.assertIn("Billerbolt", r.json()["html"])


class SignatureApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("adm", password="x", role="admin")
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.other = User.objects.create_user("oth", password="x", role="rep")
        self.a1 = MailAccount.objects.create(user=self.rep, provider="other", email="rep@a.example")
        self.a2 = MailAccount.objects.create(user=self.rep, provider="other", email="rep@b.example")
        self.a3 = MailAccount.objects.create(user=self.other, provider="other", email="oth@a.example")
        self.c = APIClient()

    def test_people_see_and_edit_only_their_own(self):
        self.c.force_authenticate(self.rep)
        self.assertEqual({a["email"] for a in self.c.get("/api/mail/signatures").json()}, {"rep@a.example", "rep@b.example"})
        self.assertEqual(self.c.put(f"/api/mail/signatures/{self.a2.pk}", {"signature": "B sig"}, format="json").status_code, 200)
        self.a2.refresh_from_db()
        self.assertEqual(self.a2.signature, "B sig")
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.signature, "")  # each address keeps its own
        self.assertEqual(self.c.put(f"/api/mail/signatures/{self.a3.pk}", {"signature": "x"}, format="json").status_code, 404)

    def test_admin_sees_and_edits_everyone(self):
        self.c.force_authenticate(self.admin)
        self.assertEqual(len(self.c.get("/api/mail/signatures").json()), 3)
        self.assertEqual(self.c.put(f"/api/mail/signatures/{self.a3.pk}", {"signature": "Set by admin"}, format="json").status_code, 200)
        self.a3.refresh_from_db()
        self.assertEqual(self.a3.signature, "Set by admin")


class TemplateListTests(TestCase):
    def setUp(self):
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.other = User.objects.create_user("oth", password="x", role="rep")
        self.c = APIClient()
        self.c.force_authenticate(self.rep)

    def test_newest_first_with_dates_and_private_templates_hidden(self):
        old = Template.objects.create(name="Old", owner=self.rep, shared=True)
        Template.objects.filter(pk=old.pk).update(created_at=timezone.now() - datetime.timedelta(days=5))
        Template.objects.create(name="New", owner=self.rep, shared=False)
        Template.objects.create(name="Theirs private", owner=self.other, shared=False)
        Template.objects.create(name="Theirs team", owner=self.other, shared=True)
        L = self.c.get("/api/mail/templates").json()
        self.assertEqual([t["name"] for t in L], ["Theirs team", "New", "Old"])
        self.assertTrue(all(t["created_at"] and t["updated_at"] for t in L))

    def test_only_me_and_team_can_be_set(self):
        t = self.c.post("/api/mail/templates", {"name": "T", "shared": False}, format="json").json()
        self.assertFalse(t["shared"])
        self.c.force_authenticate(self.other)
        self.assertNotIn("T", [x["name"] for x in self.c.get("/api/mail/templates").json()])
        self.c.force_authenticate(self.rep)
        self.c.put(f"/api/mail/templates/{t['id']}", {"shared": True}, format="json")
        self.c.force_authenticate(self.other)
        self.assertIn("T", [x["name"] for x in self.c.get("/api/mail/templates").json()])


class SenderBreakdownTests(TestCase):
    """"Each lead owner's own mailbox": the campaign page says which addresses the blast goes out from."""

    def test_counts_per_owner_mailbox(self):
        from mail import engine
        from mail.models import Campaign, Enrollment
        boss = User.objects.create_user("boss2", password="x", role="owner")
        rep = User.objects.create_user("rep2", password="x", role="rep")
        loner = User.objects.create_user("loner2", password="x", role="rep")
        MailAccount.objects.create(user=boss, provider="other", email="boss@example.com")
        MailAccount.objects.create(user=rep, provider="other", email="rep@example.com")
        camp = Campaign.objects.create(owner=boss, name="B")
        owners = {"A1": rep, "A2": rep, "A3": boss, "A4": loner, "A5": None}
        for rid, o in owners.items():
            Record.objects.create(collection="leads", rid=rid, data={"name": rid, "owner": str(o.pk) if o else ""})
            Enrollment.objects.create(campaign=camp, lead_id=rid, email=f"{rid}@x.example")
        got = {x["email"]: x["count"] for x in engine.sender_breakdown(camp)}
        # loner has no mailbox and A5 has no owner: both fall back to the campaign owner's mailbox, like pick_account
        self.assertEqual(got, {"rep@example.com": 2, "boss@example.com": 3})
        c = APIClient()
        c.force_authenticate(boss)
        self.assertEqual(len(c.get(f"/api/mail/campaigns/{camp.pk}").json()["senders"]), 2)


class SnippetApiTests(TestCase):
    """Saved signatures and footers: team ones plus your own; only the owner or an admin changes them."""

    def setUp(self):
        self.admin = User.objects.create_user("adm", password="x", role="admin")
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.other = User.objects.create_user("oth", password="x", role="rep")
        self.viewer = User.objects.create_user("vw", password="x", role="viewer")
        self.c = APIClient()

    def make(self, u, **kw):
        self.c.force_authenticate(u)
        return self.c.post("/api/mail/snippets", {"kind": "signature", "name": "Sig", "html": "<p>Hi</p>", **kw}, format="json")

    def test_list_shows_team_and_own(self):
        team = self.make(self.rep, name="Team one").json()
        mine = self.make(self.rep, name="Private", shared=False).json()
        self.assertTrue(team["shared"])  # team by default
        self.c.force_authenticate(self.other)
        names = {n["name"] for n in self.c.get("/api/mail/snippets").json()}
        self.assertIn("Team one", names)
        self.assertNotIn("Private", names)
        self.c.force_authenticate(self.rep)
        self.assertEqual({n["id"] for n in self.c.get("/api/mail/snippets").json()}, {team["id"], mine["id"]})

    def test_only_owner_or_admin_can_edit_or_delete(self):
        sid = self.make(self.rep, kind="footer").json()["id"]
        self.c.force_authenticate(self.other)
        self.assertEqual(self.c.put(f"/api/mail/snippets/{sid}", {"name": "Hacked"}, format="json").status_code, 403)
        self.assertEqual(self.c.delete(f"/api/mail/snippets/{sid}").status_code, 403)
        self.c.force_authenticate(self.rep)
        r = self.c.put(f"/api/mail/snippets/{sid}", {"name": "Renamed"}, format="json")
        self.assertEqual((r.status_code, r.json()["name"], r.json()["kind"]), (200, "Renamed", "footer"))
        self.c.force_authenticate(self.admin)
        self.assertEqual(self.c.delete(f"/api/mail/snippets/{sid}").status_code, 200)

    def test_private_snippet_is_hidden_from_others(self):
        sid = self.make(self.rep, shared=False).json()["id"]
        self.c.force_authenticate(self.other)
        self.assertEqual(self.c.put(f"/api/mail/snippets/{sid}", {"name": "x"}, format="json").status_code, 404)

    def test_viewers_cannot_create(self):
        self.assertEqual(self.make(self.viewer).status_code, 403)


class StepSnippetTests(TestCase):
    """Blasts and drips: a saved signature or footer per email, and the address + unsubscribe line always stay."""
    make, start = CampaignScheduleTests.make, CampaignScheduleTests.start
    sent = StepSignatureTests.sent

    def setUp(self):
        from mail.models import MailSettings, Snippet
        CampaignScheduleTests.setUp(self)
        self.box.signature, self.box.from_name = "Account signature", "Adam Friedman"
        self.box.save()
        s = MailSettings.get()
        s.company, s.footer_html = "ZFC", "<p>TEAM FOOTER</p>"
        s.save()
        self.sig = Snippet.objects.create(kind="signature", name="Biller Bolt", owner=self.owner,
                                          html="Best, {{user.first_name}} / Biller Bolt | Payment Automation")
        self.foot = Snippet.objects.create(kind="footer", name="Biller Bolt footer", owner=self.owner,
                                           html="Biller Bolt · 1654 Calle Tulipan, San Juan, PR")

    def assert_compliance(self, html):
        self.assertIn("1 Main St", html)
        self.assertIn("ZFC", html)
        self.assertIn("/e/u/", html)  # unsubscribe link

    def test_saved_signature_replaces_the_account_signature(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "signature": True, "sig_id": self.sig.pk})
        self.assertIn("Best, Adam / Biller Bolt", m.html)
        self.assertNotIn("Account signature", m.html)
        self.assertNotIn("{{", m.html)
        self.assert_compliance(m.html)

    def test_no_signature_still_means_none(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "signature": False, "sig_id": self.sig.pk})
        self.assertNotIn("Biller Bolt |", m.html)
        self.assertNotIn("Account signature", m.html)

    def test_team_footer_by_default(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>"})
        self.assertIn("TEAM FOOTER", m.html)
        self.assert_compliance(m.html)

    def test_footer_none_keeps_address_and_unsubscribe(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "footer_id": "none"})
        self.assertNotIn("TEAM FOOTER", m.html)
        self.assert_compliance(m.html)

    def assert_own_address(self, html):
        self.assertEqual(html.count("1654 Calle Tulipan"), 1)
        self.assertNotIn("1 Main St", html)
        self.assertNotIn("ZFC", html)
        self.assertNotIn("TEAM FOOTER", html)
        self.assertIn("/e/u/", html)  # unsubscribe always stays

    def test_saved_footer_replaces_the_team_footer_and_address(self):
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "footer_id": self.foot.pk})
        self.assert_own_address(m.html)

    def test_inserted_snippets_are_not_added_twice(self):
        body = (f'<p>Hello</p><div data-crm-sig="{self.sig.pk}">Best, {{{{user.first_name}}}} / Biller Bolt | Payment Automation</div>'
                f'<div data-crm-footer="{self.foot.pk}">Biller Bolt · 1654 Calle Tulipan, San Juan, PR</div>')
        m = self.sent({"subject": "Hi", "html": body, "signature": True, "sig_id": self.sig.pk, "footer_id": self.foot.pk})
        self.assertEqual(m.html.count("Biller Bolt | Payment Automation"), 1)
        self.assertEqual(m.html.count("1654 Calle Tulipan"), 1)
        self.assertIn("Best, Adam", m.html)
        self.assertNotIn("Account signature", m.html)
        self.assert_own_address(m.html)

    def test_preview_uses_the_picks(self):
        r = self.c.post("/api/mail/preview", {"html": "<p>Hello</p>", "account": self.box.pk, "signature": True, "bulk": True,
                                              "sig_id": self.sig.pk, "footer_id": self.foot.pk}, format="json").json()
        self.assertIn("Best, Adam / Biller Bolt", r["html"])
        self.assertIn("1654 Calle Tulipan", r["html"])
        self.assertNotIn("TEAM FOOTER", r["html"])

    def test_inserted_footer_replaces_the_team_address(self):
        body = f'<p>Hello</p><div data-crm-footer="{self.foot.pk}">Biller Bolt · 1654 Calle Tulipan, San Juan, PR</div>'
        m = self.sent({"subject": "Hi", "html": body})
        self.assert_own_address(m.html)

    def test_empty_saved_footer_keeps_the_team_address(self):
        self.foot.html = ""
        self.foot.save()
        m = self.sent({"subject": "Hi", "html": "<p>Hello</p>", "footer_id": self.foot.pk})
        self.assert_compliance(m.html)

    def test_preview_shows_the_saved_footer_address(self):
        r = self.c.post("/api/mail/preview", {"html": "<p>Hello</p>", "account": self.box.pk, "bulk": True,
                                              "footer_id": self.foot.pk}, format="json").json()
        self.assertIn("1654 Calle Tulipan", r["html"])
        self.assertNotIn("1 Main St", r["html"])
        self.assertIn("Unsubscribe", r["html"])

    def test_new_campaign_does_not_stop_on_reply_by_default(self):
        cid = self.c.post("/api/mail/campaigns", {"name": "D", "kind": "drip", "steps": [{"subject": "Hi"}]}, format="json").json()["id"]
        self.assertFalse(self.Campaign.objects.get(pk=cid).stop_on_reply)
        self.assertFalse(self.c.get(f"/api/mail/campaigns/{cid}").json()["stop_on_reply"])


class CampaignSourceTests(TestCase):
    """The campaign remembers which Lead Group its recipients were added from."""
    make = CampaignScheduleTests.make

    def setUp(self):
        CampaignScheduleTests.setUp(self)

    def test_lead_group_is_recorded_and_counts_add_up(self):
        cid = self.c.post("/api/mail/campaigns", {"name": "G", "kind": "blast", "account": self.box.pk}, format="json").json()["id"]
        url = f"/api/mail/campaigns/{cid}/enroll"
        self.c.post(url, {"lead_ids": ["L0", "L1"], "source": {"id": "g1", "name": "Interested Leads"}}, format="json")
        self.c.post(url, {"lead_ids": ["L2"], "source": {"id": "g1", "name": "Interested Leads"}}, format="json")
        self.c.post(url, {"lead_ids": ["L3"], "source": {"id": "g2", "name": "Texas Tow Leads"}}, format="json")
        self.c.post(url, {"lead_ids": ["L3"], "source": {"id": "g2", "name": "Texas Tow Leads"}}, format="json")  # already in: not counted
        groups = self.c.get(f"/api/mail/campaigns/{cid}").json()["audience"]["groups"]
        self.assertEqual([(g["name"], g["added"]) for g in groups], [("Interested Leads", 3), ("Texas Tow Leads", 1)])

    def test_no_source_records_nothing(self):
        c = self.make()
        self.assertEqual((c.audience or {}).get("groups"), None)


class CampaignRemoveGroupTests(TestCase):
    """Taking a whole Lead Group out of a blast or drip."""
    make = CampaignScheduleTests.make

    def setUp(self):
        CampaignScheduleTests.setUp(self)
        from mail.models import Enrollment
        self.Enrollment = Enrollment
        self.cid = self.c.post("/api/mail/campaigns", {"name": "G", "kind": "drip", "account": self.box.pk,
                                                       "steps": [{"subject": "Hi", "html": "<p>Hi</p>"}, {"subject": "Again", "html": "<p>x</p>"}]},
                               format="json").json()["id"]
        url = f"/api/mail/campaigns/{self.cid}/enroll"
        self.c.post(url, {"lead_ids": ["L0", "L1", "L2"], "source": {"id": "g1", "name": "WSAA Attendee 2026"}}, format="json")
        self.c.post(url, {"lead_ids": ["L3", "L4"], "source": {"id": "g2", "name": "Texas Tow Leads"}}, format="json")

    def remove(self, **body):
        return self.c.post(f"/api/mail/campaigns/{self.cid}/action", {"action": "removegroup", **body}, format="json")

    def test_counts_per_group_are_returned(self):
        p0 = self.Enrollment.objects.get(campaign_id=self.cid, email="p0@example.com")
        Message.objects.create(campaign_id=self.cid, enrollment=p0, account=self.box, folder="sent", sent_at=timezone.now())
        gc = self.c.get(f"/api/mail/campaigns/{self.cid}").json()["group_counts"]
        self.assertEqual(gc, {"WSAA Attendee 2026": {"people": 3, "sent": 1}, "Texas Tow Leads": {"people": 2, "sent": 0}})

    def test_unsent_people_leave_emailed_people_stay_and_queue_is_dropped(self):
        E = self.Enrollment
        p0, p1 = E.objects.get(email="p0@example.com"), E.objects.get(email="p1@example.com")
        p0.step = 1
        p0.save()
        sent = Message.objects.create(campaign_id=self.cid, enrollment=p0, account=self.box, folder="sent", sent_at=timezone.now())
        Message.objects.create(campaign_id=self.cid, enrollment=p0, account=self.box, folder="scheduled")
        Message.objects.create(campaign_id=self.cid, enrollment=p1, account=self.box, folder="outbox")
        other = Message.objects.create(campaign_id=self.cid, enrollment=E.objects.get(email="p3@example.com"), account=self.box, folder="outbox")
        r = self.remove(group="g1", name="WSAA Attendee 2026")
        self.assertEqual(r.status_code, 200, r.content)
        j = r.json()
        self.assertEqual((j["removed"], j["kept"], j["stopped"]), (2, 1, 1))
        self.assertEqual([g["id"] for g in j["audience"]["groups"]], ["g2"])
        left = dict(E.objects.filter(campaign_id=self.cid).values_list("email", "status"))
        self.assertEqual(left, {"p0@example.com": "stopped", "p3@example.com": "active", "p4@example.com": "active"})
        self.assertEqual(E.objects.get(email="p0@example.com").source, "WSAA Attendee 2026")  # send history keeps its group
        self.assertTrue(Message.objects.filter(pk=sent.pk, enrollment__email="p0@example.com").exists())
        self.assertEqual(set(Message.objects.filter(campaign_id=self.cid).values_list("pk", flat=True)), {sent.pk, other.pk})
        self.assertEqual(j["stats"]["recipients"], 3)

    def test_replied_person_is_kept_as_is(self):
        self.Enrollment.objects.filter(email="p2@example.com").update(status="replied")
        j = self.remove(group="g1").json()
        self.assertEqual((j["removed"], j["kept"]), (2, 1))
        self.assertEqual(self.Enrollment.objects.get(email="p2@example.com").status, "replied")

    def test_removed_people_can_be_added_again(self):
        self.remove(group="g1")
        r = self.c.post(f"/api/mail/campaigns/{self.cid}/enroll", {"lead_ids": ["L0"], "source": {"id": "g1", "name": "WSAA Attendee 2026"}},
                        format="json").json()
        self.assertEqual(r["added"], 1)

    def test_unknown_group_and_other_users_are_refused(self):
        self.assertEqual(self.remove(group="nope").status_code, 400)
        other = User.objects.create_user("rep", password="x", role="rep")
        cl = APIClient()
        cl.force_authenticate(other)
        r = cl.post(f"/api/mail/campaigns/{self.cid}/action", {"action": "removegroup", "group": "g1"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.Enrollment.objects.filter(campaign_id=self.cid).count(), 5)


class CampaignHistoryTests(TestCase):
    """Send history: each send with its Lead Groups, times and people."""

    def setUp(self):
        from mail.models import Campaign, Enrollment
        self.owner = User.objects.create_user("boss", password="x", role="owner")
        self.box = MailAccount.objects.create(user=self.owner, provider="other", email="boss@example.com")
        self.c = APIClient()
        self.c.force_authenticate(self.owner)
        self.Campaign, self.Enrollment = Campaign, Enrollment

    def sent(self, camp, i, group, at, folder="sent"):
        e, _ = self.Enrollment.objects.get_or_create(campaign=camp, email=f"p{i}@example.com", defaults={"lead_id": f"L{i}", "source": group})
        return Message.objects.create(campaign=camp, enrollment=e, account=self.box, direction="out", folder=folder,
                                      from_addr=self.box.email, sent_at=at if folder == "sent" else None, opens=1 if i % 2 else 0)

    def test_blast_sends_are_split_by_a_break_and_show_groups(self):
        camp = self.Campaign.objects.create(name="B", kind="blast", owner=self.owner)
        t1 = timezone.now() - datetime.timedelta(days=1)
        for i in range(3):
            self.sent(camp, i, "Gas", t1 + datetime.timedelta(minutes=i))
        t2 = timezone.now() - datetime.timedelta(hours=1)
        self.sent(camp, 3, "Fuel", t2)
        self.sent(camp, 4, "", t2 + datetime.timedelta(minutes=5))
        self.sent(camp, 5, "Fuel", None, folder="failed")
        h = self.c.get(f"/api/mail/campaigns/{camp.pk}/history").json()
        keys = [s["key"] for s in h["sends"]]
        self.assertEqual(keys[0], "failed")
        newest, older = h["sends"][1], h["sends"][2]
        self.assertEqual((newest["count"], older["count"]), (2, 3))
        self.assertEqual({g["name"]: g["count"] for g in newest["groups"]}, {"Fuel": 1, "": 1})
        self.assertEqual(older["groups"], [{"name": "Gas", "count": 3}])
        self.assertEqual(older["opened"], 1)
        people = self.c.get(f"/api/mail/campaigns/{camp.pk}/history?send={older['key']}").json()["people"]
        self.assertEqual([p["email"] for p in people], ["p0@example.com", "p1@example.com", "p2@example.com"])
        self.assertTrue(all(p["sent_at"] and p["group"] == "Gas" for p in people))
        self.assertTrue(self.c.get("/api/mail/campaigns").json()[0]["stats"]["last_sent"])

    def test_drip_rows_are_the_emails_of_the_series(self):
        camp = self.Campaign.objects.create(name="D", kind="drip", owner=self.owner, steps=[{}, {}])
        t = timezone.now() - datetime.timedelta(days=3)
        for i in range(2):
            self.sent(camp, i, "Tow", t)
            self.sent(camp, i, "Tow", t + datetime.timedelta(days=2))
        h = self.c.get(f"/api/mail/campaigns/{camp.pk}/history").json()
        self.assertEqual([(s["label"], s["count"]) for s in h["sends"]], [("Email 1", 2), ("Email 2", 2)])

    def test_adding_from_a_lead_group_marks_each_person(self):
        Record.objects.create(collection="leads", rid="L9", data={"name": "Acme", "owner": str(self.owner.pk),
                                                                  "contacts": [{"name": "Pat", "email": "pat@example.com"}]})
        camp = self.Campaign.objects.create(name="B", kind="blast", owner=self.owner)
        self.c.post(f"/api/mail/campaigns/{camp.pk}/enroll", {"lead_ids": ["L9"], "source": {"id": "g", "name": "Interested Leads"}}, format="json")
        self.assertEqual(self.Enrollment.objects.get(campaign=camp).source, "Interested Leads")


class SyncSentFilingTests(TestCase):
    """Mail we sent must never land in Inbox when sync pulls it in."""
    def setUp(self):
        from mail import engine
        self.engine = engine
        self.owner = User.objects.create_user("own2", password="x", role="owner")
        self.hello = MailAccount.objects.create(user=self.owner, provider="gmail", email="hello@example.com", sent_folder="[Gmail]/Sent Mail")
        self.adam = MailAccount.objects.create(user=self.owner, provider="gmail", email="adam@example.com")
        self.n = 0

    def put(self, acct, kind, frm, to, cc=()):
        self.n += 1
        p = {"message_id": f"<m{self.n}@x>", "in_reply_to": "", "references": "", "from": frm, "to": list(to), "cc": list(cc),
             "subject": "Hi", "html": "", "text": "Hello", "files": [], "date": None}
        folder = acct.sent_folder if kind == "sent" else "INBOX"
        return self.engine.store(acct, kind, folder, self.n, p, "", {})

    def test_sent_folder_mail_is_sent_even_from_an_alias(self):
        m = self.put(self.hello, "sent", "Biller Bolt <news@example.com>", ["lead@client.com"])
        self.assertEqual((m.folder, m.direction), ("sent", "out"))

    def test_copy_of_another_mailboxs_send_is_sent(self):
        m = self.put(self.hello, "inbox", "Adam <adam@example.com>", ["lead@client.com"])
        self.assertEqual((m.folder, m.direction), ("sent", "out"))

    def test_mailgun_copy_is_sent(self):
        MailAccount.objects.create(user=self.owner, provider="mailgun", email="hello@example.com", mailgun_domain="mg.example.com")
        m = self.put(self.hello, "inbox", "Biller Bolt <hello@mg.example.com>", ["lead@client.com"])
        self.assertEqual((m.folder, m.direction), ("sent", "out"))

    def test_mailgun_smtp_copy_is_sent(self):
        self.hello.smtp_host, self.hello.smtp_username = "smtp.mailgun.org", "postmaster@mg.example.com"
        self.hello.save()
        m = self.put(self.hello, "inbox", "Biller Bolt <news@mg.example.com>", ["lead@client.com"])
        self.assertEqual((m.folder, m.direction), ("sent", "out"))

    def test_teammate_writing_to_this_mailbox_is_inbox(self):
        m = self.put(self.hello, "inbox", "Adam <adam@example.com>", ["Hello <hello@example.com>"])
        self.assertEqual((m.folder, m.direction), ("inbox", "in"))

    def test_outside_mail_is_inbox(self):
        m = self.put(self.hello, "inbox", "Lead <lead@client.com>", ["hello@example.com"])
        self.assertEqual((m.folder, m.direction), ("inbox", "in"))
