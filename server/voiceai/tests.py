"""Tests for AI calling: audio conversion, TwiML, the AI call API, the AI dialer mode and the AI's prompt and tools.
No network: Mistral, Anthropic and Twilio are never called."""
import xml.etree.ElementTree as ET
import asyncio
from types import SimpleNamespace
from unittest import mock

import numpy as np
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from aicalls.models import AICall, AISettings
from core.models import Record, User
from phone import dialer as D
from phone.models import Call, DialerCampaign, DialerLead, PhoneNumber, PhoneProvider, PhoneSettings
from . import audio as A
from . import brain as B
from . import store

TONE_SECS = 0.5


def tone(freq, secs=TONE_SECS, rate=A.TTS_RATE, amp=0.5):
    t = np.arange(int(secs * rate)) / rate
    return (amp * np.sin(2 * np.pi * freq * t)).astype("<f4")


def rms(x):
    return float(np.sqrt(np.mean(np.square(x.astype(np.float64)))))


class AudioTests(TestCase):
    """pcm float32 24 kHz (Mistral speech) -> 8 kHz mu-law (Twilio)."""

    def test_mulaw_round_trip(self):
        x = np.linspace(-1, 1, 2001).astype("<f4")
        y = A.mulaw_decode(A.mulaw_encode(x))
        self.assertLess(float(np.max(np.abs(y - x))), 0.035)  # G.711 is ~8-bit log: small error everywhere
        self.assertEqual(A.mulaw_encode(np.zeros(4, "<f4")), bytes([0xFF]) * 4)  # silence is 0xFF

    def test_mulaw_clips(self):
        self.assertEqual(A.mulaw_encode(np.array([5.0, -5.0], "<f4")), A.mulaw_encode(np.array([1.0, -1.0], "<f4")))

    def test_phone_encoder_frames(self):
        enc = A.PhoneEncoder()
        pcm = tone(440).tobytes()
        frames = []
        for i in range(0, len(pcm), 4 * 997):  # odd chunk sizes, like a network stream
            frames += enc.feed(pcm[i:i + 4 * 997])
        frames += enc.flush()
        self.assertTrue(all(len(f) == A.FRAME_BYTES for f in frames))
        total = len(frames) * A.FRAME_BYTES
        self.assertAlmostEqual(total / A.PHONE_RATE, TONE_SECS, delta=0.03)  # 24k samples -> 8k samples, same length in time

    def test_odd_byte_chunks(self):
        enc = A.PhoneEncoder()
        pcm = tone(440).tobytes()
        frames = enc.feed(pcm[:4001]) + enc.feed(pcm[4001:]) + enc.flush()
        self.assertAlmostEqual(len(frames) * A.FRAME_BYTES / A.PHONE_RATE, TONE_SECS, delta=0.03)

    def test_speech_band_kept_and_aliasing_removed(self):
        def through(freq):
            enc = A.PhoneEncoder()
            out = b"".join(enc.feed(tone(freq).tobytes()) + enc.flush())
            return A.mulaw_decode(out)[400:-400]  # skip the filter's edges
        self.assertGreater(rms(through(1000)), 0.3)      # a 1 kHz tone (amplitude 0.5, rms 0.35) passes
        self.assertLess(rms(through(7000)), 0.02)        # 7 kHz would fold to 1 kHz at 8 kHz: the low-pass removes it

    def test_reset_drops_buffered_audio(self):
        enc = A.PhoneEncoder()
        enc.feed(tone(440, 0.013).tobytes())
        enc.reset()
        self.assertEqual(enc.flush(), [])

    def test_seconds_of_tts(self):
        self.assertAlmostEqual(A.seconds_of_tts(A.TTS_RATE * 4), 1.0)


def make_world(test):
    test.owner = User.objects.create_user("own", password="x", role="owner")
    test.rep = User.objects.create_user("rep", password="x", role="rep")
    test.dialer_mgr = User.objects.create_user("dm", password="x", role="manager", perms=["dialer"])
    test.p = PhoneProvider.objects.create(name="Twilio", kind="twilio", account="AC" + "0" * 32)
    test.num = PhoneNumber.objects.create(provider=test.p, number="+19025550100")
    s = AISettings.load()
    s.mistral_api_key, s.anthropic_api_key = "mk-test-000000000000", "sk-ant-test-0000000000"
    s.save()
    ps = PhoneSettings.load()
    ps.dnc_check = True
    ps.save()
    test.camp = DialerCampaign.objects.create(name="AI test", mode="ai", provider=test.p, calling_hours=False, ai_concurrent=2,
                                              ai_consent_only=False, amd=False)
    Record.objects.create(collection="leads", rid="L1", data={"name": "Acme Fuel", "contacts": [
        {"name": "Dana Smith", "phone": "+19025550142", "consent": True}]})
    Record.objects.create(collection="leads", rid="L2", data={"name": "Beta Gas", "contacts": [{"name": "No Consent", "phone": "+19025550143"}]})


@override_settings(PHONE_SKIP_SIGNATURE=True, PUBLIC_URL="https://crm.example.com")
class TwimlTests(TestCase):
    def setUp(self):
        make_world(self)

    def stream(self, xml):
        root = ET.fromstring(xml)
        st = root.find("./Connect/Stream")
        self.assertIsNotNone(st, xml)
        params = {p.get("name"): p.get("value") for p in st.findall("Parameter")}
        return st.get("url"), params

    def test_dialer_ai_mode_connects_the_stream(self):
        dl = DialerLead.objects.create(campaign=self.camp, lead_id="L1", lead_name="Acme Fuel", phone="+19025550142", contact_name="Dana Smith")
        call = Call.objects.create(provider=self.p, kind="dialer", campaign=self.camp, dialer_lead=dl, to_number=dl.phone, lead_id="L1",
                                   status="ringing", sid="CA1")
        r = self.client.post(f"/tw/{self.p.pk}/dialer?call={call.pk}", {"CallSid": "CA1", "AnsweredBy": "human"})
        self.assertEqual(r.status_code, 200)
        url, params = self.stream(r.content)
        self.assertEqual(url, "wss://crm.example.com/voice-ai/stream")  # no query string: Twilio doesn't allow one
        ai = AICall.objects.get(call=call)
        self.assertEqual((ai.kind, ai.status, ai.campaign_id), ("dialer", "starting", self.camp.pk))
        self.assertEqual(store.check_token(params["token"]), ai.pk)
        dl.refresh_from_db()
        self.assertEqual(dl.status, "connected")

    def test_stream_token_is_signed_and_single_use(self):
        ai = AICall.objects.create(kind="test", phone="+19025550142", user=self.owner)
        tok = store.stream_token(ai)
        self.assertIsNone(store.check_token(tok[:-2] + "xx"))
        self.assertIsNone(store.check_token(""))
        self.assertIsNotNone(store.setup(ai.pk))     # first use claims it
        self.assertIsNone(store.setup(ai.pk))        # a second stream with the same token is refused

    def test_test_call_answer_and_bad_call(self):
        call = Call.objects.create(provider=self.p, kind="ai", to_number="+19025550142", status="ringing", sid="CA2")
        ai = AICall.objects.create(kind="test", call=call, phone=call.to_number, user=self.owner)
        r = self.client.post(f"/tw/{self.p.pk}/ai?call={call.pk}", {"CallSid": "CA2"})
        url, params = self.stream(r.content)
        self.assertEqual(store.check_token(params["token"]), ai.pk)
        r = self.client.post(f"/tw/{self.p.pk}/ai?call=999999", {"CallSid": "nope"})
        self.assertIn(b"<Hangup", r.content)

    def test_transfer_twiml(self):
        call = Call.objects.create(provider=self.p, kind="ai", to_number="+19025550142", from_number="+19025550100", status="in-progress", sid="CA3")
        AICall.objects.create(kind="test", call=call, user=self.owner, transfer_to=f"client:{self.owner.pk}", transferred=True)
        r = self.client.post(f"/tw/{self.p.pk}/ai-transfer?call={call.pk}", {"CallSid": "CA3"})
        self.assertIn(f"<Identity>u{self.owner.pk}</Identity>".encode(), r.content)
        AICall.objects.filter(call=call).update(transfer_to="number:+19025550199")
        r = self.client.post(f"/tw/{self.p.pk}/ai-transfer?call={call.pk}", {"CallSid": "CA3"})
        self.assertIn(b"<Number>+19025550199</Number>", r.content)
        AICall.objects.filter(call=call).update(transfer_to="")
        r = self.client.post(f"/tw/{self.p.pk}/ai-transfer?call={call.pk}", {"CallSid": "CA3"})
        self.assertIn(b"<Say>", r.content)

    def test_unanswered_test_call_is_closed(self):
        call = Call.objects.create(provider=self.p, kind="ai", to_number="+19025550142", status="ringing", sid="CA4")
        ai = AICall.objects.create(kind="test", call=call, user=self.owner)
        self.client.post(f"/tw/{self.p.pk}/status?call={call.pk}", {"CallSid": "CA4", "CallStatus": "no-answer"})
        ai.refresh_from_db()
        self.assertEqual(ai.status, "ended")
        self.assertIn("no-answer", ai.error)


@override_settings(PUBLIC_URL="https://crm.example.com", VOICEAI_PUBLIC_WS="")
class ApiPermissionTests(TestCase):
    def setUp(self):
        make_world(self)
        self.c = APIClient()

    def test_test_call_is_admin_only(self):
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post("/api/ai/test-call", {"to": "9025550142"}, format="json").status_code, 403)
        self.c.force_authenticate(self.dialer_mgr)
        self.assertEqual(self.c.post("/api/ai/test-call", {"to": "9025550142"}, format="json").status_code, 403)

    def test_test_call_needs_keys_number_and_respects_dnc(self):
        self.c.force_authenticate(self.owner)
        self.assertEqual(self.c.post("/api/ai/test-call", {"to": ""}, format="json").status_code, 400)
        from phone import services as S
        S.add_dnc("+19025550142", "test")
        r = self.c.post("/api/ai/test-call", {"to": "9025550142"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Do Not Call", r.json()["detail"])
        s = AISettings.load()
        s.anthropic_api_key = ""
        s.save()
        r = self.c.post("/api/ai/test-call", {"to": "9025550177"}, format="json")
        self.assertIn("keys", r.json()["detail"])

    def test_test_call_places_a_twilio_call(self):
        self.c.force_authenticate(self.owner)
        with mock.patch("phone.providers.Twilio.call", return_value="CA-new") as m:
            r = self.c.post("/api/ai/test-call", {"to": "(902) 555-0177"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("/tw/%d/ai?call=" % self.p.pk, m.call_args.args[2])
        a = AICall.objects.get(pk=r.json()["id"])
        self.assertEqual((a.kind, a.call.sid, a.call.kind, a.phone), ("test", "CA-new", "ai", "+19025550177"))

    def test_settings_show_ws_base_and_never_keys(self):
        self.c.force_authenticate(self.owner)
        j = self.c.get("/api/ai/settings").json()
        self.assertEqual(j["wsBase"], "wss://crm.example.com")
        self.assertTrue(j["canTestCall"])
        self.assertNotIn("mk-test-000000000000", str(j))

    def test_call_detail_access(self):
        a = AICall.objects.create(kind="test", user=self.owner, phone="+19025550142", transcript=[{"who": "ai", "text": "Hi", "t": 0}])
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.get(f"/api/ai/calls/{a.pk}").status_code, 404)
        self.assertEqual(self.c.get("/api/ai/calls").json()["calls"], [])
        self.c.force_authenticate(self.dialer_mgr)
        self.assertEqual(self.c.get(f"/api/ai/calls/{a.pk}").json()["transcript"][0]["text"], "Hi")
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post(f"/api/ai/calls/{a.pk}/takeover").status_code, 404)

    def test_hangup_and_takeover(self):
        call = Call.objects.create(provider=self.p, kind="ai", to_number="+19025550142", status="in-progress", sid="CA9")
        a = AICall.objects.create(kind="test", call=call, user=self.owner, status="live")
        self.c.force_authenticate(self.dialer_mgr)
        with mock.patch("phone.providers.Twilio.redirect") as red:
            self.assertEqual(self.c.post(f"/api/ai/calls/{a.pk}/takeover").status_code, 200)
        self.assertIn("/ai-transfer?call=", red.call_args.args[1])
        a.refresh_from_db()
        self.assertEqual(a.transfer_to, f"client:{self.dialer_mgr.pk}")
        with mock.patch("phone.providers.Twilio.hangup") as hang:
            self.c.post(f"/api/ai/calls/{a.pk}/hangup")
        hang.assert_called_once_with("CA9")

    def test_ai_mode_needs_keys_and_concurrency_is_checked(self):
        self.c.force_authenticate(self.dialer_mgr)
        url = f"/api/dialer/campaigns/{self.camp.pk}"
        self.assertEqual(self.c.patch(url, {"ai_concurrent": 0}, format="json").status_code, 400)
        self.assertEqual(self.c.patch(url, {"ai_concurrent": 5}, format="json").json()["ai_concurrent"], 5)
        s = AISettings.load()
        s.mistral_api_key = ""
        s.save()
        self.assertEqual(self.c.patch(url, {"mode": "ai"}, format="json").status_code, 400)


@override_settings(PUBLIC_URL="https://crm.example.com")
class AIDialerTests(TestCase):
    def setUp(self):
        make_world(self)

    def queue(self, n, phone="+19025550142", lead=None):
        self.seq = getattr(self, "seq", 0)
        out = []
        for _ in range(n):
            self.seq += 1
            out.append(DialerLead.objects.create(campaign=self.camp, lead_id=lead or f"Q{self.seq}", lead_name="Acme", phone=phone,
                                                 contact_name="Dana", phones=[{"phone": phone, "name": "Dana"}]))
        return out

    def test_paces_to_concurrent_calls_without_agents(self):
        self.queue(5)
        self.p.cps = 10
        self.p.save()
        self.camp.status = "running"
        self.camp.save()
        with mock.patch("phone.providers.Twilio.call", side_effect=[f"CA{i}" for i in range(10)]) as m:
            D.run_campaign(self.camp)
            self.assertEqual(m.call_count, 2)       # ai_concurrent = 2
            D.run_campaign(self.camp)
            self.assertEqual(m.call_count, 2)       # still 2 live calls: nothing more
            Call.objects.filter(sid="CA0").update(status="completed", ended_at=D.now())
            D.run_campaign(self.camp)
            self.assertEqual(m.call_count, 3)
        self.assertIn("/dialer?call=", m.call_args.args[2])

    def test_consent_only_skips_contacts_without_consent(self):
        self.camp.ai_consent_only = True
        self.camp.save()
        ok, = self.queue(1, "+19025550142", "L1")
        no, = self.queue(1, "+19025550143", "L2")
        with mock.patch("phone.services.line_type", return_value="mobile"):
            got = D.due_leads(self.camp, 5)
        self.assertEqual([x.pk for x in got], [ok.pk])
        no.refresh_from_db()
        self.assertEqual((no.status, no.last_result), ("skipped", "No AI call consent"))

    def test_ai_disposition_callback_and_dnc(self):
        dl, dl2 = self.queue(2)
        call = Call.objects.create(provider=self.p, kind="dialer", campaign=self.camp, dialer_lead=dl, to_number=dl.phone, lead_id="L1")
        at = D.now() + D.datetime.timedelta(hours=3)
        D.ai_dispose(call, "callback", "Call back at 3", at)
        dl.refresh_from_db()
        self.assertEqual((dl.status, dl.next_at), ("callback", at))
        call2 = Call.objects.create(provider=self.p, kind="dialer", campaign=self.camp, dialer_lead=dl2, to_number=dl2.phone, lead_id="L1")
        D.ai_dispose(call2, "dnc")
        dl2.refresh_from_db()
        from phone import services as S
        self.assertEqual(dl2.status, "dnc")
        self.assertTrue(S.is_dnc(dl2.phone))

    def test_finish_logs_on_the_lead_and_applies_the_outcome(self):
        dl, = self.queue(1, lead="L1")
        call = Call.objects.create(provider=self.p, kind="dialer", campaign=self.camp, dialer_lead=dl, to_number=dl.phone, lead_id="L1",
                                   status="in-progress", answered_at=D.now())
        a = AICall.objects.create(kind="dialer", call=call, campaign=self.camp, lead_id="L1", phone=dl.phone, contact_name="Dana Smith",
                                  status="live", answered_at=D.now())
        store.finish(a.pk, "not_interested", "Not interested right now.", usage={"in_tokens": 1_000_000, "out_tokens": 100_000})
        a.refresh_from_db()
        self.assertEqual((a.status, a.outcome), ("ended", "not_interested"))
        self.assertAlmostEqual(a.cost["claude"], 3.0)  # $2 in + $1 out at Sonnet 5.5 list prices
        acts = Record.objects.filter(collection="activities")
        self.assertEqual(acts.count(), 1)
        self.assertIn("Not interested right now.", acts.first().data.get("text", ""))
        call.refresh_from_db()
        self.assertTrue(call.logged)
        store.finish(a.pk, "done")  # a second finish does nothing
        self.assertEqual(Record.objects.filter(collection="activities").count(), 1)

    def test_practice_provider_simulates_ai_calls(self):
        pp = PhoneProvider.objects.create(name="Practice", kind="practice")
        PhoneNumber.objects.create(provider=pp, number="+19025550101")
        self.camp.provider = pp
        self.camp.save()
        dl, = self.queue(1)
        call = D.place(self.camp, dl)
        D.answered(call, "human", 0)
        D.practice_ai_call(call, 12)
        a = AICall.objects.get(call=call)
        self.assertTrue(a.outcome)
        self.assertEqual(len(a.transcript), 3)


class BrainTests(TestCase):
    def test_fill_ins(self):
        ctx = {"contact.first_name": "Dana", "lead.name": "", "_custom": {"fleet": 12}}
        self.assertEqual(B.fill("Hi {{contact.first_name}} at {{lead.name|your company}}, {{lead.fleet}} trucks", ctx),
                         "Hi Dana at your company, 12 trucks")
        self.assertEqual(B.fill("{{ unknown | there }}", {}), "there")

    def test_tools(self):
        t = B.tools([("interested", "Interested"), ("dnc", "Do not call")], can_transfer=False)
        names = [x["name"] for x in t]
        self.assertEqual(names, ["end_call", "do_not_call"])
        self.assertEqual(t[0]["input_schema"]["properties"]["outcome"]["enum"], ["interested", "dnc"])
        self.assertTrue(all(x["eager_input_streaming"] and x["strict"] for x in t))
        self.assertIn("transfer_to_human", [x["name"] for x in B.tools([], True)])

    def test_system_prompt(self):
        p = B.system_prompt({"company": "BillerBolt", "contact_name": "Dana", "lead_name": "Acme", "goal": "Book a demo",
                             "opening": "Hi, I'm an AI assistant.", "script": "Be brief.", "max_minutes": 4, "can_transfer": True})
        for s in ("BillerBolt", "Dana", "Book a demo", "Be brief.", "under 4 minutes", "transfer_to_human", "Never say or suggest you are a human"):
            self.assertIn(s, p)
        self.assertIn("offer a callback", B.system_prompt({"can_transfer": False}))

    def test_tool_calls_skips_truncated_and_refused(self):
        blk = SimpleNamespace(type="tool_use", id="t1", name="end_call", input={"outcome": "done", "summary": "ok"})
        bad = SimpleNamespace(type="tool_use", id="t2", name="end_call", input={"summary": "no outcome"})
        msg = SimpleNamespace(stop_reason="tool_use", content=[blk, bad])
        self.assertEqual([x[0] for x in B.tool_calls(msg)], ["t1"])
        self.assertEqual(B.tool_calls(SimpleNamespace(stop_reason="max_tokens", content=[blk])), [])
        self.assertEqual(B.tool_calls(SimpleNamespace(stop_reason="refusal", content=[blk])), [])

    def test_with_user_merges_into_tool_results(self):
        b = B.Brain("sk-ant-test", "sys", [])
        b.add_assistant([{"type": "text", "text": "One moment."}])
        b.add_tool_results([{"type": "tool_result", "tool_use_id": "t1", "content": "failed", "is_error": True}])
        msgs = b.with_user("hello?")
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[-1]["content"][-1], {"type": "text", "text": "hello?"})
        b.note("Wrap up.")
        self.assertEqual(b.with_user("x")[-1], {"role": "system", "content": "Wrap up."})


class PracticeAuthTests(TestCase):
    @override_settings(PUBLIC_URL="https://crm.example.com", CSRF_TRUSTED_ORIGINS=["http://localhost:8090"])
    def test_origin_check(self):
        from .asgi import origin_ok
        ws = SimpleNamespace(headers={"origin": "https://crm.example.com"})
        self.assertTrue(origin_ok(ws))
        self.assertTrue(origin_ok(SimpleNamespace(headers={"origin": "http://localhost:8090"})))
        self.assertFalse(origin_ok(SimpleNamespace(headers={"origin": "https://evil.example"})))
        self.assertFalse(origin_ok(SimpleNamespace(headers={})))

    def test_session_user(self):
        u = User.objects.create_user("dm", password="x", role="manager", perms=["dialer"])
        rep = User.objects.create_user("rep", password="x", role="rep")
        self.client.force_login(u)
        self.assertEqual(store.user_from_session(self.client.session.session_key), u)
        self.client.force_login(rep)
        self.assertIsNone(store.user_from_session(self.client.session.session_key))
        self.assertIsNone(store.user_from_session("nope"))
        self.assertIsNone(store.user_from_session(None))


# ---------------- the conversation engine, with fake speech services and a fake Claude ----------------
from django.test import SimpleTestCase  # noqa: E402
from websockets.protocol import State  # noqa: E402

from . import engine as E  # noqa: E402


class FakeSpeaker:
    def __init__(self, key, voice, model):
        self.chars, self.q, self.ws, self.flushes = 0, asyncio.Queue(), SimpleNamespace(state=State.OPEN), 0

    async def open(self):
        return self

    async def add(self, text):
        self.chars += len(text)
        await self.q.put(b"\0\0\0\0" * 2400 * max(1, len(text) // 10))

    async def flush(self):
        self.flushes += 1

    async def end(self):
        await self.q.put(None)

    async def audio(self):
        while (x := await self.q.get()) is not None:
            yield x

    async def close(self):
        pass


class FakeTranscriber:
    def __init__(self, key, on_event, encoding, rate, model=None, silence_ms=None):
        self.on_event, self.seconds = on_event, 0.0
        self.silence_ms = silence_ms

    async def start(self):
        pass

    async def send(self, audio):
        self.seconds += len(audio) / 8000

    async def close(self):
        pass


class FakeTransport:
    def __init__(self):
        self.audio, self.marks, self.events, self.cleared, self.hung = 0, [], [], 0, False
        self.conv = None

    async def send_audio(self, pcm):
        self.audio += len(pcm)

    async def end_of_reply(self, mark):
        self.marks.append(mark)

    async def clear(self):
        self.cleared += 1

    async def event(self, data):
        self.events.append(data)

    async def hangup(self):
        self.hung = True

    async def transfer(self, reason):
        return False, "Nobody is free."


def text_block(t):
    return SimpleNamespace(type="text", text=t)


def tool_block(i, name, inp):
    return SimpleNamespace(type="tool_use", id=i, name=name, input=inp)


class EngineTests(SimpleTestCase):
    """Turn-taking, barge-in and tool handling. Nothing touches the network or the database."""

    def run_conv(self, replies, script):
        """replies: list of (text, [tool blocks]) Claude gives in order. script(conv, tx) drives the caller side."""
        saved = []

        def fake_db(fn):
            async def run(*a, **kw):
                saved.append((fn.__name__, a, kw))
                return {"propose": (True, "Written down."), "proposed": {},
                        "find_times": (True, "Open times: Tuesday at 10 AM (start: 2026-12-22T14:00:00+00:00)."),
                        "book_meeting": (True, "Booked: Tuesday at 10 AM.")}.get(fn.__name__)
            return run

        async def reply(brain, msgs, on_text):
            text, tools = replies.pop(0)
            for word in text.split(" "):
                await on_text(word + " ")
                await asyncio.sleep(0)
            content = ([text_block(text)] if text else []) + tools
            return SimpleNamespace(content=content, stop_reason="tool_use" if tools else "end_turn")

        async def summarize(brain, transcript):
            return "Summary."

        cfg = {"id": 1, "kind": "practice", "mistral_key": "m", "anthropic_key": "a", "voice_id": "v", "tts_model": "t",
               "opening": "Hi, I'm an AI assistant.", "outcomes": [("interested", "Interested"), ("callback", "Call back")],
               "can_transfer": False, "max_secs": 300, "system": "sys", "tools": []}
        tx = FakeTransport()

        async def main():
            conv = E.Conversation(cfg, tx, "pcm_s16le", 16000)
            tx.conv = conv
            await conv.start()
            await script(conv, tx)
            await conv.close()
            return conv

        with mock.patch.object(E, "Speaker", FakeSpeaker), mock.patch.object(E, "Transcriber", FakeTranscriber), \
                mock.patch.object(E, "db", fake_db), mock.patch.object(E, "TURN_GRACE", 0), \
                mock.patch.object(B.Brain, "reply", reply), mock.patch.object(B.Brain, "summarize", summarize):
            conv = asyncio.run(asyncio.wait_for(main(), 10))
        return conv, tx, saved

    @staticmethod
    async def settle(conv, tx, n=1):
        """Wait until n replies have been sent, then report them played."""
        for _ in range(200):
            if len(tx.marks) >= n and not (conv.current and not conv.current.task.done()):
                break
            await asyncio.sleep(0.01)
        for m in list(conv.pending_marks):
            conv.played(m)

    @staticmethod
    async def say(conv, text, eager=False):
        await conv.on_stt("turn.start", {})
        await conv.on_stt("transcription.text.delta", {"text": text})
        if eager:
            await conv.on_stt("turn.eager_end", {})
            await asyncio.sleep(0.05)
        await conv.on_stt("turn.end", {})

    def test_opening_then_reply_then_end_call(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "Sure, I'm interested.")
            await self.settle(conv, tx, 2)
            for _ in range(100):
                if tx.hung:
                    break
                await asyncio.sleep(0.02)

        conv, tx, saved = self.run_conv([("Great, I'll note that. Goodbye!", [tool_block("t1", "end_call", {"outcome": "interested", "summary": "Wants info."})])], script)
        self.assertTrue(tx.hung)
        self.assertGreater(tx.audio, 0)
        self.assertEqual([x["who"] for x in conv.lines], ["ai", "caller", "ai"])
        self.assertEqual(conv.result["outcome"], "interested")
        fin = [s for s in saved if s[0] == "finish"][0]
        self.assertEqual(fin[1][1:3], ("interested", "Wants info."))
        # the tool result went back into the history, after Claude's turn
        self.assertEqual(conv.brain.messages[-1]["content"][0]["tool_use_id"], "t1")

    def test_calendar_lookup_then_the_ai_carries_on(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "Could we set up a video call?")
            await self.settle(conv, tx, 2)
            await self.settle(conv, tx, 3)  # the AI offers the times without waiting for the caller
            await self.say(conv, "Tuesday at ten works. It's dana at acme dot com.")
            await self.settle(conv, tx, 4)
            await self.settle(conv, tx, 5)

        conv, tx, saved = self.run_conv([
            ("Sure, let me check the calendar.", [tool_block("t1", "find_meeting_times", {"date": "", "part_of_day": "any"})]),
            ("I have Tuesday at ten. Does that work?", []),
            ("Great, booking that now.", [tool_block("t2", "book_meeting", {"start": "2026-12-22T14:00:00+00:00", "email": "dana@acme.com"})]),
            ("You're booked for Tuesday at ten; the invite is on its way.", []),
        ], script)
        self.assertEqual([s[0] for s in saved if s[0] in ("find_times", "book_meeting")], ["find_times", "book_meeting"])
        self.assertGreaterEqual(len(tx.marks), 5)
        self.assertIn("Meeting booked", " ".join(x["text"] for x in conv.lines if x["who"] == "note"))
        self.assertFalse(tx.hung)

    def test_barge_in_clears_audio_and_keeps_the_cut_reply(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "Tell me more.")
            for _ in range(100):  # wait until the AI is talking
                if len(tx.marks) >= 2 or (conv.current and conv.current.said):
                    break
                await asyncio.sleep(0.01)
            await conv.on_stt("turn.start", {})  # the caller talks over it
            await conv.on_stt("transcription.text.delta", {"text": "Wait, hold on"})
            await asyncio.sleep(0.05)

        conv, tx, _ = self.run_conv([("We help fleets save money on fuel with a simple card that works everywhere.", [])], script)
        self.assertGreaterEqual(tx.cleared, 1)
        self.assertIsNone(conv.current)
        last_ai = conv.brain.messages[-1]
        self.assertEqual(last_ai["role"], "assistant")

    def test_speculative_reply_is_used_when_the_words_match(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "What does it cost?", eager=True)
            await self.settle(conv, tx, 2)

        conv, tx, saved = self.run_conv([("It depends on your fleet size.", [])], script)
        timing = [s for s in saved if s[0] == "add_timing"]
        self.assertEqual(len(timing), 1)
        self.assertTrue(timing[0][1][1]["early"])  # Claude started before the turn ended
        self.assertEqual([m["role"] for m in conv.brain.messages], ["user", "assistant"])

    def test_failed_transfer_lets_the_ai_carry_on(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "Can I talk to a person?")
            await self.settle(conv, tx, 2)
            await self.settle(conv, tx, 3)

        conv, tx, _ = self.run_conv([("One moment, I'll connect you.", [tool_block("t1", "transfer_to_human", {"reason": "asked"})]),
                                     ("Sorry, nobody is free. Can someone call you back?", [])], script)
        self.assertFalse(tx.hung)
        self.assertTrue(any(x.get("is_error") for m in conv.brain.messages if m["role"] == "user" and isinstance(m["content"], list) for x in m["content"]))
        self.assertIn("call you back", conv.lines[-1]["text"])


@override_settings(PUBLIC_URL="https://crm.example.com", VOICEAI_PUBLIC_WS="")
class SetupCallTests(TestCase):
    """The AI interviews the campaign owner and proposes settings; Apply saves them with the campaign form's checks."""

    def setUp(self):
        make_world(self)
        self.c = APIClient()
        self.a = AICall.objects.create(kind="setup", campaign=self.camp, user=self.dialer_mgr)

    def test_propose_checks_each_setting(self):
        ok, msg = store.propose(self.a.pk, {
            "ai_goal": "Book a demo", "ai_script": "You are calling fuel stations.", "ai_transfer_to": "number",
            "ai_transfer_number": "858-583-6130", "ai_max_minutes": 4, "hours_start": "9:00", "days": [0, 1, 2, 3, 4],
            "dispositions": [{"name": "Demo booked", "then": "done"}, {"name": "Call back", "then": "callback"}, {"name": "Remove me", "then": "dnc"}],
            "ai_voice_id": "v1"}, {"v1": "Jane"})
        self.assertTrue(ok, msg)
        p = AICall.objects.get(pk=self.a.pk).proposed
        self.assertEqual((p["ai_transfer_number"], p["hours_start"], p["ai_voice_name"]), ("+18585836130", "09:00", "Jane"))
        self.assertEqual([d["k"] for d in p["dispositions"]], ["demo_booked", "call_back", "remove_me"])
        self.assertTrue(p["dispositions"][2]["dnc"] and p["dispositions"][2]["done"])
        ok, msg = store.propose(self.a.pk, {"ai_max_minutes": 99, "hours_end": "25:00", "ai_voice_id": "nope", "ai_goal": "Sell"}, {"v1": "Jane"})
        self.assertFalse(ok)
        self.assertIn("ai_max_minutes", msg)
        p = AICall.objects.get(pk=self.a.pk).proposed
        self.assertEqual((p["ai_goal"], p["ai_max_minutes"]), ("Sell", 4))  # valid parts kept, bad parts not saved

    def test_setup_config(self):
        with mock.patch("aicalls.providers.voices", return_value=([{"id": "v1", "name": "Jane", "languages": ["en_us"], "gender": "female"}], "mistral", "")):
            cfg = store.setup(self.a.pk)
        self.assertEqual(cfg["kind"], "setup")
        self.assertEqual([t["name"] for t in cfg["tools"]], ["save_settings", "finish_setup"])
        self.assertIn("AI test", cfg["system"])
        self.assertIn("v1: Jane", cfg["system"])
        self.assertIn("what are these calls for", cfg["opening"])
        self.assertEqual(cfg["voice_ids"], {"v1": "Jane"})

    def test_apply_uses_campaign_checks_and_permissions(self):
        store.propose(self.a.pk, {"ai_goal": "Book a demo", "ai_concurrent": 4, "dispositions": [{"name": "Interested", "then": "done"}]})
        url = f"/api/ai/calls/{self.a.pk}/apply"
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post(url).status_code, 404)
        self.c.force_authenticate(self.dialer_mgr)
        r = self.c.post(url)
        self.assertEqual(r.status_code, 200, r.content)
        self.camp.refresh_from_db()
        self.assertEqual((self.camp.ai_goal, self.camp.ai_concurrent), ("Book a demo", 4))
        self.assertEqual([d["n"] for d in D.dispositions(self.camp)], ["Interested"])
        # a bad combination is refused by the same checks as the form
        AICall.objects.filter(pk=self.a.pk).update(proposed={"ai_transfer_to": "number", "ai_transfer_number": ""})
        self.camp.ai_transfer_number = ""
        self.camp.save()
        self.assertEqual(self.c.post(url).status_code, 400)

    def test_setup_phone_call_needs_dialer_access_and_a_campaign(self):
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post("/api/ai/test-call", {"to": "8585836130", "setup": True, "campaign": self.camp.pk}, format="json").status_code, 403)
        self.c.force_authenticate(self.dialer_mgr)
        self.assertEqual(self.c.post("/api/ai/test-call", {"to": "8585836130", "setup": True}, format="json").status_code, 400)
        with mock.patch("phone.providers.Twilio.call", return_value="CA-setup"):
            r = self.c.post("/api/ai/test-call", {"to": "858-583-6130", "setup": True, "campaign": self.camp.pk}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        a = AICall.objects.get(pk=r.json()["id"])
        self.assertEqual((a.kind, a.campaign_id, a.phone), ("setup", self.camp.pk, "+18585836130"))

    def test_prompt_lists_every_setting(self):
        p = B.setup_prompt({"campaign": "Fuel", "current": {"ai_goal": "Book a demo", "dispositions": [{"n": "Interested"}]}})
        for label in B.FIELD_NAMES.values():
            self.assertIn(label, p)
        self.assertIn("Book a demo", p)
        self.assertEqual(set(B.SETUP_FIELDS), set(B.FIELD_NAMES))


class SetupEngineTests(EngineTests):
    def test_save_settings_keeps_the_conversation_going(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "We sell fuel cards to gas stations.")
            await self.settle(conv, tx, 2)
            await asyncio.sleep(0.1)
            await self.say(conv, "Yes, book a demo.")
            await self.settle(conv, tx, 3)
            for _ in range(100):
                if tx.hung:
                    break
                await asyncio.sleep(0.02)

        conv, tx, saved = self.run_conv([
            ("Got it. Should a good call end with a booked demo?", [tool_block("t1", "save_settings", {"ai_script": "You call gas stations."})]),
            ("Great, that's set. Click Apply to campaign on your screen. Bye!", [tool_block("t2", "finish_setup", {"summary": "Goal and script set."})]),
        ], script)
        self.assertIn("propose", [s[0] for s in saved])
        self.assertFalse(any(m["role"] == "user" and isinstance(m["content"], list) and any(x.get("is_error") for x in m["content"] if isinstance(x, dict))
                             for m in conv.brain.messages))
        # the caller's next words went into the same user turn as the tool result
        turn = [m for m in conv.brain.messages if m["role"] == "user" and isinstance(m["content"], list)][0]
        self.assertEqual([x["type"] for x in turn["content"]], ["tool_result", "text"])
        self.assertTrue(tx.hung)
        self.assertEqual(conv.result["summary"], "Goal and script set.")


class InterruptionTests(EngineTests):
    def test_echo_and_uh_huh_do_not_cut_the_ai_off(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await self.say(conv, "Tell me more.")
            for _ in range(100):
                if conv.current and conv.current.said:
                    break
                await asyncio.sleep(0.01)
            await conv.on_stt("turn.start", {})
            await conv.on_stt("transcription.text.delta", {"text": "We help fleets"})  # its own voice through the speaker
            await conv.on_stt("transcription.text.delta", {"text": " mm-hmm"})
            self.assertEqual(tx.cleared, 0)
            conv.heard = ""
            await conv.on_stt("transcription.text.delta", {"text": "Mm-hmm."})
            await conv.on_stt("turn.end", {})
            await self.settle(conv, tx, 2)

        conv, tx, _ = self.run_conv([("We help fleets save money on fuel with a simple card that works everywhere.", [])], script)
        self.assertEqual(tx.cleared, 0)
        self.assertEqual([x["who"] for x in conv.lines], ["ai", "caller", "ai"])  # the uh-huh wasn't taken as a turn

    def test_rules(self):
        ai = set(E._norm("We help fleets save money on fuel"))
        self.assertTrue(E.is_echo(E._norm("help fleets save"), ai))
        self.assertFalse(E.is_echo(E._norm("how much does it cost"), ai))
        self.assertTrue(E.is_backchannel(E._norm("Uh-huh, okay.")))
        self.assertFalse(E.is_backchannel(E._norm("okay but how much")))


class TidyTests(TestCase):
    def test_empty_fill_ins_read_cleanly(self):
        self.assertEqual(B.tidy(B.fill("Hi, this is an AI assistant calling on behalf of {{company}}.", {})),
                         "Hi, this is an AI assistant calling.")
        self.assertEqual(B.tidy(B.fill("Hi {{contact.first_name}}, quick question.", {})), "Hi, quick question.")
        self.assertEqual(B.tidy(B.fill("Calling for {{company}} today.", {"company": "BillerBolt"})), "Calling for BillerBolt today.")


class AgentTrainingTests(TestCase):
    def setUp(self):
        make_world(self)
        self.c = APIClient()

    def test_admin_saves_training_and_reps_cannot(self):
        body = {"instructions": "Be warm.", "knowledge": [{"title": "Pricing", "text": "The card is free."}, {"title": "", "text": ""}],
                "responseSpeed": "patient", "interruptions": "hard", "replyLength": "detailed"}
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.post("/api/ai/settings", body, format="json").status_code, 403)
        self.c.force_authenticate(self.owner)
        r = self.c.post("/api/ai/settings", body, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["knowledge"], [{"title": "Pricing", "text": "The card is free."}])  # blank entries dropped
        self.assertEqual((r.json()["responseSpeed"], r.json()["interruptions"], r.json()["replyLength"]), ("patient", "hard", "detailed"))
        self.assertEqual(self.c.post("/api/ai/settings", {"responseSpeed": "warp"}, format="json").status_code, 400)
        self.assertEqual(self.c.post("/api/ai/settings", {"knowledge": [{"title": "Big", "text": "x" * 60001}]}, format="json").status_code, 400)

    def test_every_call_gets_the_training(self):
        s = AISettings.load()
        s.instructions, s.knowledge = "Never promise a price.", [{"title": "Hours", "text": "Open 9 to 5 Eastern."}]
        s.response_speed, s.interruptions, s.reply_length = "fast", "easy", "detailed"
        s.save()
        a = store.new_practice(self.owner, self.camp.id, "", "")
        cfg = store.setup(a, claim=False)
        self.assertIn("Never promise a price.", cfg["system"])
        self.assertIn("Open 9 to 5 Eastern.", cfg["system"])
        self.assertIn("answer it fully", cfg["system"])
        self.assertEqual((cfg["silence_ms"], cfg["interruptions"]), (350, "easy"))
        # campaign instructions come after the general ones, so they win
        self.camp.ai_script = "Campaign rule."
        self.camp.save()
        cfg = store.setup(a, claim=False)
        self.assertLess(cfg["system"].index("Never promise a price."), cfg["system"].index("Campaign rule."))


class InterruptionLevelTests(EngineTests):
    def floor(self, level, heard):
        cfg = {"id": 1, "kind": "practice", "mistral_key": "m", "anthropic_key": "a", "voice_id": "v", "tts_model": "t", "opening": "Hi.",
               "outcomes": [], "can_transfer": False, "max_secs": 300, "system": "sys", "tools": [], "interruptions": level, "silence_ms": 800}
        with mock.patch.object(E, "Transcriber", FakeTranscriber), mock.patch.object(E.B, "Brain", mock.MagicMock()):
            conv = E.Conversation(cfg, FakeTransport(), "pcm_s16le", 16000)
        self.assertEqual(conv.stt.silence_ms, 800)
        return conv.wants_floor(heard)

    def test_levels(self):
        self.assertTrue(self.floor("easy", "okay"))
        self.assertFalse(self.floor("normal", "okay"))
        self.assertTrue(self.floor("normal", "how much"))
        self.assertFalse(self.floor("hard", "how much"))
        self.assertTrue(self.floor("hard", "wait"))
        self.assertTrue(self.floor("hard", "how much does it cost"))


class ElevenLabsTests(TestCase):
    """ElevenLabs as the voice service: settings, voice choice, the engine's event mapping. No network."""

    def setUp(self):
        s = AISettings.load()
        s.mistral_api_key, s.anthropic_api_key = "mk-test-000000000000", "sk-ant-test-0000000000"
        s.elevenlabs_api_key = "el-test-0000000000000"
        s.default_voice_id, s.default_voice_name = "voice_485", "Eric"
        s.save()

    def test_pick_voice_follows_the_service(self):
        s = AISettings.load()
        self.assertEqual(store.pick_voice(s, "", "voice_483"), "voice_483")
        s.speech_provider = "elevenlabs"
        # a Mistral campaign voice is skipped; no ElevenLabs default yet -> the ElevenLabs fallback
        self.assertEqual(store.pick_voice(s, "", "voice_483"), "21m00Tcm4TlvDq8ikWAM")
        s.elevenlabs_voice_id = "pNInz6obpgDQGcFmaJgB"
        self.assertEqual(store.pick_voice(s, "", "voice_483"), "pNInz6obpgDQGcFmaJgB")
        self.assertEqual(store.pick_voice(s, "EXAVITQu4vr4xnSDxMaL", ""), "EXAVITQu4vr4xnSDxMaL")
        cfg = store.speech_cfg(s)
        self.assertEqual((cfg["speech"], cfg["speech_key"], cfg["tts_model"]), ("elevenlabs", "el-test-0000000000000", "eleven_flash_v2_5"))

    def test_settings_api_switches_service_and_default_voice(self):
        u = User.objects.create_user("own", password="x", role="owner")
        c = APIClient()
        c.force_authenticate(u)
        self.assertEqual(c.post("/api/ai/settings", {"speechProvider": "nope"}, format="json").status_code, 400)
        j = c.post("/api/ai/settings", {"speechProvider": "elevenlabs"}, format="json").json()
        self.assertEqual((j["speechProvider"], j["elevenlabs"]["hasKey"], j["defaultVoice"]["id"]), ("elevenlabs", True, ""))
        self.assertEqual(c.post("/api/ai/voices/default", {"id": "voice_478", "name": "Sarah"}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/ai/voices/default", {"id": "pNInz6obpgDQGcFmaJgB", "name": "Adam"}, format="json").status_code, 200)
        s = AISettings.load()
        self.assertEqual((s.elevenlabs_voice_id, s.default_voice_id), ("pNInz6obpgDQGcFmaJgB", "voice_485"))  # Mistral's default kept
        with mock.patch("aicalls.providers.eleven_voices", return_value=[]) as ev:
            v = c.get("/api/ai/voices").json()
        ev.assert_called_once_with("el-test-0000000000000")
        self.assertEqual((v["provider"], v["source"], v["voices"][0]["id"]), ("elevenlabs", "presets", "21m00Tcm4TlvDq8ikWAM"))

    def test_eleven_voice_list_mapping(self):
        from aicalls import providers as AP
        page = {"voices": [{"voice_id": "pNInz6obpgDQGcFmaJgB", "name": "Adam", "category": "premade",
                            "labels": {"gender": "male", "accent": "american"}, "verified_languages": [{"language": "en"}]},
                           {"voice_id": "abcdefghijABCDEFGHIJ", "name": "My clone", "category": "cloned", "labels": {}}],
                "has_more": False}
        with mock.patch("aicalls.providers.requests.get", return_value=SimpleNamespace(status_code=200, json=lambda: page)) as g:
            vs = AP.eleven_voices("k")
        self.assertEqual(g.call_args.kwargs["headers"], {"xi-api-key": "k"})
        self.assertEqual([(x["name"], x["gender"], x["languages"], x["custom"]) for x in vs],
                         [("Adam", "male", ["en"], False), ("My clone", "", [], True)])

    def test_pcm16_becomes_float32(self):
        from . import eleven_rt as R
        out = np.frombuffer(R.s16_to_f32(np.array([0, 16384, -32768], dtype="<i2").tobytes()), dtype="<f4")
        self.assertEqual(list(out), [0.0, 0.5, -1.0])
        sp = R.Speaker("k", "v", "m")
        a, b = sp._pcm(b"\x00\x40\x00"), sp._pcm(b"\x80")  # a sample split across two chunks
        self.assertEqual(len(a) + len(b), 8)


class ElevenLabsEngineTests(EngineTests):
    def test_resent_transcripts_replace_instead_of_append(self):
        """ElevenLabs sends the whole utterance each time (transcription.text.set), sometimes corrected."""
        heard = []

        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await conv.on_stt("turn.start", {})
            await conv.on_stt("transcription.text.set", {"text": "How match"})
            await conv.on_stt("transcription.text.set", {"text": "How much is it?"})
            heard.append(conv.heard)
            await conv.on_stt("turn.end", {})
            await self.settle(conv, tx, 2)

        conv, tx, _ = self.run_conv([("It depends on your fleet size.", [])], script)
        self.assertEqual(heard, ["How much is it?"])
        self.assertEqual([x["text"] for x in conv.lines if x["who"] == "caller"], ["How much is it?"])

    def test_elevenlabs_classes_are_picked(self):
        from . import eleven_rt as R
        self.assertEqual(E.speech_classes({"speech": "elevenlabs"}), (R.Transcriber, R.Speaker))
        self.assertEqual(E.speech_classes({"speech": "mistral"}), (E.Transcriber, E.Speaker))


class BargeInTests(EngineTests):
    """Round 3: a manager barges in on an AI call, coaches it, and hands it back."""

    def test_hold_keeps_the_ai_quiet_then_release_carries_on(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            await conv.hold("Pat")
            marks = len(tx.marks)
            await self.say(conv, "Who is this now?")
            await asyncio.sleep(0.1)
            self.assertEqual(len(tx.marks), marks)  # the AI didn't answer while held
            self.assertIsNone(conv.current)
            await conv.release("Pat")
            await self.settle(conv, tx, marks + 1)

        conv, tx, _ = self.run_conv([("Thanks for holding. Where were we?", [])], script)
        whos = [x["who"] for x in conv.lines]
        self.assertEqual(whos[:4], ["ai", "note", "caller", "note"])
        self.assertIn("Pat joined", conv.lines[1]["text"])
        self.assertEqual(conv.lines[-1]["who"], "ai")
        self.assertFalse(conv.held)

    def test_coach_note_reaches_the_ai(self):
        async def script(conv, tx):
            await self.settle(conv, tx, 1)
            conv.coach("Mention the 2-week free trial")
            self.assertIn("free trial", conv.brain._note)

        conv, _, _ = self.run_conv([], script)
        self.assertTrue(any(x["who"] == "note" and "Coach" in x["text"] for x in conv.lines))


class ListenAudioTests(TestCase):
    def test_browser_pcm_becomes_phone_mulaw(self):
        import numpy as np
        from voiceai.asgi import pcm16_to_mulaw8k
        pcm = (np.sin(np.arange(640) / 5) * 8000).astype("<i2").tobytes()  # 40 ms at 16 kHz
        out = pcm16_to_mulaw8k(pcm)
        self.assertEqual(len(out), 320)  # 40 ms at 8 kHz, one byte a sample
        self.assertEqual(pcm16_to_mulaw8k(b""), b"")
