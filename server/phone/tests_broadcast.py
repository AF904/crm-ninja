"""Round 5: voice broadcast (press 1 / press 9 / voicemail drop), the consent rule and the line-type lookup."""
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Record, User
from phone import dialer as D
from phone import services as S
from phone.models import AgentSession, Call, DialerCampaign, DialerLead, DncEntry, LineType, PhoneNumber, PhoneProvider


@override_settings(PHONE_SKIP_SIGNATURE=True, PUBLIC_URL="https://crm.example.com")
class BroadcastTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("own", password="x", role="owner")
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.p = PhoneProvider.objects.create(name="Twilio", kind="twilio", account="AC" + "0" * 32, secret="s", enabled=True)
        PhoneNumber.objects.create(provider=self.p, number="+19025550100", dialer=True)
        self.c = DialerCampaign.objects.create(name="Promo", mode="broadcast", provider=self.p, owner=self.owner, calling_hours=False,
                                               bc_message_text="Hi, this is Acme.", vm_drop_text="Hi, Acme here, call us back.",
                                               ai_concurrent=2, status="running")
        Record.objects.create(collection="leads", rid="L1", data={"name": "Acme", "contacts": [{"name": "Dana", "phone": "+19025550142", "consent": True}]})
        Record.objects.create(collection="leads", rid="L2", data={"name": "Beta", "contacts": [{"name": "Lee", "phone": "+19025550143"}]})
        Record.objects.create(collection="leads", rid="L3", data={"name": "Gamma", "contacts": [{"name": "Kim", "phone": "+19025550144"}]})

    def dl(self, lead, phone, camp=None):
        return DialerLead.objects.create(campaign=camp or self.c, lead_id=lead, phones=[{"phone": phone, "name": "x"}], phone=phone)

    def call_for(self, dl, **kw):
        dl.status = "connected" if kw.get("answered_at") else "dialing"
        dl.save()
        return Call.objects.create(provider=self.p, kind="dialer", campaign=self.c, dialer_lead=dl, to_number=dl.phone, lead_id=dl.lead_id,
                                   status="ringing", **kw)

    # ---- consent rule
    def test_consent_landline_and_move_to_people(self):
        people = DialerCampaign.objects.create(name="Humans", mode="power", provider=self.p)
        self.c.nonconsent_campaign = people
        self.c.save()
        LineType.objects.create(number="+19025550143", type="landline")
        LineType.objects.create(number="+19025550144", type="nonFixedVoip")
        a, b, cc = self.dl("L1", "+19025550142"), self.dl("L2", "+19025550143"), self.dl("L3", "+19025550144")
        with mock.patch.object(S, "line_type", wraps=S.line_type) as lt:
            got = D.due_leads(self.c, 5)
        self.assertEqual({x.pk for x in got}, {a.pk, b.pk})   # consent; landline
        cc.refresh_from_db()
        self.assertEqual(cc.status, "skipped")
        self.assertIn("Moved to Humans", cc.last_result)
        self.assertTrue(DialerLead.objects.filter(campaign=people, lead_id="L3", phone="+19025550144").exists())
        self.assertNotIn(mock.call("+19025550142"), lt.call_args_list)  # consent: no lookup needed

    def test_landlines_need_consent_when_turned_off(self):
        self.c.consent_landlines = False
        self.c.save()
        LineType.objects.create(number="+19025550143", type="landline")
        self.dl("L2", "+19025550143")
        self.assertEqual(D.due_leads(self.c, 5), [])

    def test_line_type_lookup_is_saved(self):
        fetch = mock.Mock(return_value=SimpleNamespace(line_type_intelligence={"type": "mobile", "carrier_name": "Big Cell"}))
        client = SimpleNamespace(lookups=SimpleNamespace(v2=SimpleNamespace(phone_numbers=lambda n: SimpleNamespace(fetch=fetch))))
        with mock.patch("phone.providers.Twilio.client", lambda s: client):
            self.assertEqual(S.line_type("+19025550199"), "mobile")
            self.assertEqual(S.line_type("+19025550199"), "mobile")
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(LineType.objects.get(number="+19025550199").carrier, "Big Cell")

    def test_lookup_off_means_unknown(self):
        from phone.models import PhoneSettings
        ps = PhoneSettings.load()
        ps.line_lookup = False
        ps.save()
        with mock.patch("phone.providers.Twilio.client") as cl:
            self.assertEqual(S.line_type("+19025550199"), "")
        cl.assert_not_called()

    # ---- placing and answering
    def test_paced_by_lines_without_agents_and_waits_for_beep(self):
        for i in range(3):
            Record.objects.create(collection="leads", rid=f"C{i}", data={"name": "x", "contacts": [{"phone": f"+1902555020{i}", "consent": True}]})
            self.dl(f"C{i}", f"+1902555020{i}")
        self.p.cps = 5
        self.p.save()
        self.c.provider = self.p
        with mock.patch("phone.providers.Twilio.call", return_value="CA1") as m:
            D.run_campaign(self.c)
        self.assertEqual(m.call_count, 2)
        self.assertEqual(m.call_args.kwargs["amd_mode"], "DetectMessageEnd")
        self.assertTrue(m.call_args.kwargs["amd"])

    def test_answer_twiml(self):
        call = self.call_for(self.dl("L1", "+19025550142"))
        r = self.client.post(f"/tw/{self.p.pk}/dialer?call={call.pk}", {"AnsweredBy": "human"})
        x = r.content.decode()
        self.assertIn("<Gather", x)
        self.assertIn("Hi, this is Acme.", x)
        self.assertIn("press 9", x)
        self.assertIn("bc-key", x)
        call2 = self.call_for(self.dl("L2", "+19025550143"))
        x2 = self.client.post(f"/tw/{self.p.pk}/dialer?call={call2.pk}", {"AnsweredBy": "machine_end_beep"}).content.decode()
        self.assertIn("call us back", x2)
        self.assertNotIn("<Gather", x2)

    def test_voicemail_only_hangs_up_on_people(self):
        self.c.bc_voicemail_only = True
        self.c.abandon_message = "Sorry, wrong time."
        self.c.save()
        call = self.call_for(self.dl("L1", "+19025550142"))
        x = self.client.post(f"/tw/{self.p.pk}/dialer?call={call.pk}", {"AnsweredBy": "human"}).content.decode()
        self.assertIn("Sorry, wrong time.", x)
        self.assertNotIn("<Gather", x)

    def test_press_9_adds_dnc(self):
        dl = self.dl("L1", "+19025550142")
        call = self.call_for(dl, answered_at=timezone.now())
        x = self.client.post(f"/tw/{self.p.pk}/bc-key?call={call.pk}", {"Digits": "9"}).content.decode()
        self.assertIn("won't get these calls", x)
        self.assertTrue(DncEntry.objects.filter(number="+19025550142", source="broadcast").exists())
        dl.refresh_from_db()
        self.assertEqual(dl.status, "dnc")

    def test_press_1_connects_a_ready_agent(self):
        s = AgentSession.objects.create(user=self.rep, campaign=self.c, state="ready")
        dl = self.dl("L1", "+19025550142")
        call = self.call_for(dl, answered_at=timezone.now())
        x = self.client.post(f"/tw/{self.p.pk}/bc-key?call={call.pk}", {"Digits": "1"}).content.decode()
        self.assertIn(s.conference, x)
        s.refresh_from_db()
        self.assertEqual(s.state, "on_call")

    def test_press_1_no_agent_makes_task_and_result(self):
        dl = self.dl("L1", "+19025550142")
        call = self.call_for(dl, answered_at=timezone.now())
        x = self.client.post(f"/tw/{self.p.pk}/bc-key?call={call.pk}", {"Digits": "1"}).content.decode()
        self.assertIn("everyone is busy", x)
        self.assertTrue(Record.objects.filter(collection="tasks", lead_id="L1").exists())
        D.ended(call, "completed", 30)
        dl.refresh_from_db()
        self.assertEqual(dl.status, "done")
        self.assertIn("Pressed 1", dl.last_result)

    def test_heard_message_result(self):
        dl = self.dl("L1", "+19025550142")
        call = self.call_for(dl)
        D.answered(call, "human")
        D.ended(call, "completed", 40)
        dl.refresh_from_db()
        self.assertEqual((dl.status, dl.last_result), ("done", "Heard the message"))
        self.assertTrue(Record.objects.filter(collection="activities", lead_id="L1").exists())

    def test_campaign_validation(self):
        from rest_framework.test import APIClient
        c = APIClient()
        c.force_authenticate(self.owner)
        r = c.patch(f"/api/dialer/campaigns/{self.c.pk}", {"bc_message_text": "", "bc_message_url": ""}, format="json")
        self.assertEqual(r.status_code, 400)
        r = c.patch(f"/api/dialer/campaigns/{self.c.pk}", {"nonconsent_campaign_id": self.c.pk}, format="json")
        self.assertEqual(r.status_code, 400)
