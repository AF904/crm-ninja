"""Round 3: transfers and conference calls (Twilio is mocked)."""
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Team, User
from phone import rooms
from phone.models import AgentSession, Call, DialerCampaign, DialerLead, PhoneNumber, PhoneProvider


class FakeTwilio:
    def __init__(self):
        self.created, self.updates, self.hung = [], [], []
        outer = self

        class Parts:
            def __init__(self, room):
                self.room = room

            def create(self, **kw):
                sid = f"CApart{len(outer.created)}"
                outer.created.append((self.room, kw))
                return SimpleNamespace(call_sid=sid)

        class Conf:
            def __init__(self, room):
                self.participants_ = Parts(room)

            @property
            def participants(self):
                return self.participants_

        self.conferences = Conf
        self.conferences.list = lambda **kw: []


@override_settings(PHONE_SKIP_SIGNATURE=True, PUBLIC_URL="https://crm.example.com")
class RoomTests(TestCase):
    def setUp(self):
        self.rep = User.objects.create_user("rep", password="x", role="rep", first_name="Rae")
        self.mate = User.objects.create_user("mate", password="x", role="rep", first_name="Max")
        self.other = User.objects.create_user("oth", password="x", role="rep")
        self.p = PhoneProvider.objects.create(name="Twilio", kind="twilio", account="AC" + "0" * 32, secret="s")
        PhoneNumber.objects.create(provider=self.p, number="+19025550100")
        self.call = Call.objects.create(provider=self.p, kind="manual", sid="CAparent", child_sid="CAchild", user=self.rep,
                                        from_number="+19025550100", to_number="+19025550142", status="in-progress",
                                        answered_at=timezone.now(), lead_id="L1")
        self.tw = FakeTwilio()
        self.redirects = []
        self.hung = []
        patches = [mock.patch("phone.providers.Twilio.client", lambda s: self.tw),
                   mock.patch("phone.providers.Twilio.redirect", lambda s, sid, url: self.redirects.append((sid, url))),
                   mock.patch("phone.providers.Twilio.hangup", lambda s, sid: self.hung.append(sid))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.c = APIClient()
        self.c.force_authenticate(self.rep)

    def post(self, body, call=None):
        return self.c.post(f"/api/phone/calls/{(call or self.call).pk}/room", body, format="json")

    def test_transfer_to_a_number(self):
        r = self.post({"action": "transfer", "to": "858-555-0100"})
        self.assertEqual(r.status_code, 200, r.content)
        # the customer (child leg of a browser call) moves into the room
        self.assertEqual(self.redirects[0][0], "CAchild")
        self.assertIn("/room?call=", self.redirects[0][1])
        room, kw = self.tw.created[0]
        self.assertEqual((room, kw["to"], kw["from_"]), (f"crm-{self.call.pk}", "+18585550100", "+19025550100"))
        # the rep's <Dial> ends and dial-done puts them in the room
        x = ET.fromstring(self.c.post(f"/tw/{self.p.pk}/dial-done?call={self.call.pk}").content)
        conf = x.find("./Dial/Conference")
        self.assertEqual((conf.text, conf.get("endConferenceOnExit")), (f"crm-{self.call.pk}", "false"))
        x = ET.fromstring(self.c.post(f"/tw/{self.p.pk}/room?call={self.call.pk}&role=customer").content)
        self.assertEqual(x.find("./Dial/Conference").get("endConferenceOnExit"), "true")
        # they answer: the rep drops off
        key = r.json()["parts"][0]["key"]
        self.c.post(f"/tw/{self.p.pk}/room-part?call={self.call.pk}&part={key}", {"CallStatus": "in-progress", "CallSid": "CApart0"})
        self.assertIn("CAparent", self.hung)
        self.call.refresh_from_db()
        self.assertEqual(self.call.meta["parts"][0]["status"], "in-call")

    def test_add_a_teammate_stays_on(self):
        r = self.post({"action": "add", "to": f"user:{self.mate.pk}"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.tw.created[0][1]["to"], f"client:u{self.mate.pk}")
        key = r.json()["parts"][0]["key"]
        self.c.post(f"/tw/{self.p.pk}/room-part?call={self.call.pk}&part={key}", {"CallStatus": "in-progress"})
        self.assertEqual(self.hung, [])
        self.post({"action": "leave"})
        self.assertEqual(self.hung, ["CAparent"])

    def test_team_rings_everyone_first_answer_wins(self):
        t = Team.objects.create(name="Closers")
        t.members.add(self.mate, self.other, self.rep)
        r = self.post({"action": "transfer", "to": f"team:{t.pk}"})
        parts = r.json()["parts"]
        self.assertEqual(len(parts), 2)  # not the rep themself
        self.c.post(f"/tw/{self.p.pk}/room-part?call={self.call.pk}&part={parts[0]['key']}", {"CallStatus": "in-progress"})
        self.assertIn("CApart1", self.hung)  # the other one stops ringing
        self.assertIn("CAparent", self.hung)  # transfer: the rep drops off

    def test_only_the_rep_or_admin(self):
        self.c.force_authenticate(self.other)
        self.assertEqual(self.post({"action": "transfer", "to": "8585550100"}).status_code, 404)

    def test_dnc_and_bad_numbers(self):
        from phone import services as S
        S.add_dnc("+18585550100", "test")
        self.assertIn("Do Not Call", self.post({"action": "transfer", "to": "858-555-0100"}).json()["detail"])
        self.assertEqual(self.post({"action": "transfer", "to": "12"}).status_code, 400)

    def test_incoming_call_caller_follows_into_room(self):
        inc = Call.objects.create(provider=self.p, kind="inbound", direction="in", sid="CAcaller", child_sid="CArep", user=self.rep,
                                  from_number="+19025550142", to_number="+19025550100", status="in-progress", answered_at=timezone.now())
        self.post({"action": "add", "to": "8585550100"}, call=inc)
        self.assertEqual(self.redirects[0][0], "CArep")
        x = ET.fromstring(self.c.post(f"/tw/{self.p.pk}/inbound-done?call={inc.pk}", {"DialCallStatus": "completed"}).content)
        self.assertEqual(x.find("./Dial/Conference").get("endConferenceOnExit"), "true")
        self.assertEqual(self.tw.created[0][1]["from_"], "+19025550100")

    def test_dialer_transfer_frees_the_agent(self):
        camp = DialerCampaign.objects.create(name="D", mode="power", provider=self.p, wrap_secs=30)
        s = AgentSession.objects.create(user=self.rep, campaign=camp, state="on_call", agent_call_sid="CAagent")
        dl = DialerLead.objects.create(campaign=camp, lead_id="L1", phone="+19025550142", status="connected")
        dc = Call.objects.create(provider=self.p, kind="dialer", sid="CAcust", campaign=camp, dialer_lead=dl, agent=s, user=self.rep,
                                 to_number="+19025550142", from_number="+19025550100", status="in-progress", answered_at=timezone.now())
        s.current_call = dc
        s.save()
        self.assertEqual(self.post({"action": "add", "to": "8585550100"}, call=dc).status_code, 400)
        r = self.post({"action": "transfer", "to": "8585550100"}, call=dc)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.redirects[0][0], "CAcust")
        s.refresh_from_db()
        self.assertEqual(s.state, "wrap")
        from phone import dialer as D
        D.ended(dc, "completed")  # the customer hangs up later: the agent and the lead are left alone
        dl.refresh_from_db()
        self.assertEqual(dl.status, "connected")

    def test_live_call_lists_my_call(self):
        r = self.c.get("/api/phone/live-call").json()
        self.assertEqual(r["call"]["id"], self.call.pk)
        self.assertIn(self.mate.pk, [p["id"] for p in r["people"]])
