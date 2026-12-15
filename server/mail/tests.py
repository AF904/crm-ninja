"""Round 2: shared mailboxes, AI follow-up emails (Emails to Review), AI call-back tasks."""
import datetime
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from aicalls.models import AICall, AISettings
from core.models import Record, Team, User
from mail import aifollow
from mail.models import MailAccount, Message, Template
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
