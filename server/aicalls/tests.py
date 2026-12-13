import base64
import shutil
import tempfile
from unittest import mock

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import AuditLog, User
from phone.models import DialerCampaign
from . import providers as P
from .models import DEFAULT_DISCLOSURE, AISettings, mask

MISTRAL = "mk-test-0000000000000000wxyz"     # fake keys, not real
ANTHROPIC = "sk-ant-test-00000000000000abcd"


def resp(status, data=None):
    r = mock.Mock(status_code=status)
    r.json.return_value = data if data is not None else {}
    return r


class KeyStorageTests(TestCase):
    def test_mask(self):
        self.assertEqual(mask(""), "")
        self.assertEqual(mask(MISTRAL), "••••wxyz")
        self.assertEqual(mask("short"), "••••")

    def test_encryption_round_trip(self):
        s = AISettings.load()
        s.mistral_api_key = MISTRAL
        s.anthropic_api_key = ANTHROPIC
        s.save()
        s = AISettings.load()
        self.assertNotIn(MISTRAL, s.mistral_api_key_enc)
        self.assertNotIn(ANTHROPIC, s.anthropic_api_key_enc)
        self.assertEqual(s.mistral_api_key, MISTRAL)
        self.assertEqual(s.anthropic_api_key, ANTHROPIC)
        s.mistral_api_key = ""
        self.assertEqual(s.mistral_api_key_enc, "")

    def test_load_is_singleton(self):
        self.assertEqual(AISettings.load().pk, AISettings.load().pk)
        self.assertEqual(AISettings.objects.count(), 1)


class ApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.helper = User.objects.create_user("helper", password="x", role="rep", perms=["phone", "settings"])
        self.dialer = User.objects.create_user("dialer", password="x", role="manager", perms=["dialer"])
        self.owner = User.objects.create_user("own", password="x", role="owner")
        self.c = APIClient()

    def as_(self, u):
        self.c.force_authenticate(u)

    def test_permission_gating(self):
        self.as_(self.rep)
        self.assertEqual(self.c.get("/api/ai/settings").status_code, 403)
        self.assertEqual(self.c.post("/api/ai/settings", {"mistralKey": MISTRAL}, format="json").status_code, 403)
        self.assertEqual(self.c.post("/api/ai/settings/test/mistral").status_code, 403)
        self.assertEqual(AISettings.load().mistral_api_key, "")
        # Owner/Admin only: other Admin areas, or dialer access, don't open the keys
        for u in (self.helper, self.dialer):
            self.as_(u)
            self.assertEqual(self.c.get("/api/ai/settings").status_code, 403)
            self.assertEqual(self.c.post("/api/ai/settings", {"disclosureOn": False}, format="json").status_code, 403)
            self.assertEqual(self.c.post("/api/ai/voices/default", {"id": "gb_jane_neutral"}, format="json").status_code, 403)
        self.as_(self.owner)
        self.assertEqual(self.c.get("/api/ai/settings").status_code, 200)
        self.c.force_authenticate(None)
        self.assertIn(self.c.get("/api/ai/settings").status_code, (401, 403))

    def test_set_keep_and_clear_never_returns_plaintext(self):
        self.as_(self.admin)
        r = self.c.put("/api/ai/settings", {"mistralKey": MISTRAL, "anthropicKey": ANTHROPIC}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["mistral"], {"name": "Mistral", "hasKey": True, "masked": "••••wxyz", "lastCheck": None, "lastError": ""})
        self.assertEqual(r.json()["anthropic"]["masked"], "••••abcd")
        for body in (r.content, self.c.get("/api/ai/settings").content):
            self.assertNotIn(MISTRAL.encode(), body)
            self.assertNotIn(ANTHROPIC.encode(), body)
        log = AuditLog.objects.get(collection="ai:settings")
        self.assertNotIn(MISTRAL, str(log.before) + str(log.after))
        # blank leaves the key alone
        self.c.patch("/api/ai/settings", {"mistralKey": "", "anthropicKey": "  "}, format="json")
        s = AISettings.load()
        self.assertEqual((s.mistral_api_key, s.anthropic_api_key), (MISTRAL, ANTHROPIC))
        # explicit clear
        r = self.c.post("/api/ai/settings", {"clearMistral": True}, format="json")
        self.assertFalse(r.json()["mistral"]["hasKey"])
        self.assertTrue(r.json()["anthropic"]["hasKey"])
        self.assertEqual(AISettings.load().mistral_api_key_enc, "")

    def test_rejects_junk_key(self):
        self.as_(self.admin)
        self.assertEqual(self.c.post("/api/ai/settings", {"mistralKey": "two words"}, format="json").status_code, 400)

    @mock.patch("aicalls.providers.requests.get")
    def test_connection_success_and_headers(self, get):
        self.as_(self.admin)
        self.c.post("/api/ai/settings", {"mistralKey": MISTRAL, "anthropicKey": ANTHROPIC}, format="json")
        get.return_value = resp(200, {"data": [{"id": "a"}, {"id": "b"}]})
        r = self.c.post("/api/ai/settings/test/mistral")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Connected to Mistral", r.json()["message"])
        self.assertIsNotNone(r.json()["settings"]["mistral"]["lastCheck"])
        url, kw = get.call_args.args[0], get.call_args.kwargs
        self.assertEqual(url, "https://api.mistral.ai/v1/models")
        self.assertEqual(kw["headers"], {"Authorization": f"Bearer {MISTRAL}"})
        self.assertTrue(kw["timeout"])
        self.c.post("/api/ai/settings/test/anthropic")
        self.assertEqual(get.call_args.args[0], "https://api.anthropic.com/v1/models")
        self.assertEqual(get.call_args.kwargs["headers"], {"x-api-key": ANTHROPIC, "anthropic-version": "2023-06-01"})

    @mock.patch("aicalls.providers.requests.get")
    def test_connection_failures_are_remembered(self, get):
        self.as_(self.admin)
        self.c.post("/api/ai/settings", {"anthropicKey": ANTHROPIC}, format="json")
        get.return_value = resp(401, {"error": {"message": "invalid x-api-key"}})
        r = self.c.post("/api/ai/settings/test/anthropic")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["detail"], "Anthropic didn't accept the API key.")
        self.assertEqual(AISettings.load().anthropic_last_error, "Anthropic didn't accept the API key.")
        get.side_effect = requests.ConnectionError("boom")
        r = self.c.post("/api/ai/settings/test/anthropic")
        self.assertIn("Couldn't reach Anthropic", r.json()["detail"])
        # a new key clears the old error
        r = self.c.post("/api/ai/settings", {"anthropicKey": ANTHROPIC + "x"}, format="json")
        self.assertEqual(r.json()["anthropic"]["lastError"], "")

    @mock.patch("aicalls.providers.requests.get")
    def test_connection_without_key_or_unknown_provider(self, get):
        self.as_(self.admin)
        r = self.c.post("/api/ai/settings/test/mistral")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Enter a Mistral API key", r.json()["detail"])
        self.assertEqual(self.c.post("/api/ai/settings/test/openai").status_code, 404)
        get.assert_not_called()


class DisclosureTests(TestCase):
    def test_default_on_and_editable(self):
        admin = User.objects.create_user("boss", password="x", role="admin")
        c = APIClient()
        c.force_authenticate(admin)
        j = c.get("/api/ai/settings").json()
        self.assertTrue(j["disclosureOn"])
        self.assertEqual(j["disclosureText"], DEFAULT_DISCLOSURE)
        self.assertIn("{{company}}", DEFAULT_DISCLOSURE)
        j = c.patch("/api/ai/settings", {"disclosureOn": False, "disclosureText": "Hello from an AI at {{company}}."}, format="json").json()
        self.assertFalse(j["disclosureOn"])
        self.assertEqual(AISettings.load().disclosure_text, "Hello from an AI at {{company}}.")
        self.assertEqual(c.patch("/api/ai/settings", {"disclosureText": "x" * 301}, format="json").status_code, 400)


class VoiceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.dialer = User.objects.create_user("dialer", password="x", role="manager", perms=["dialer"])
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.c = APIClient()
        self.c.force_authenticate(self.admin)

    def set_key(self):
        s = AISettings.load()
        s.mistral_api_key = MISTRAL
        s.save()

    def test_access(self):
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.get("/api/ai/voices").status_code, 403)
        self.assertEqual(self.c.get("/api/ai/voices/gb_jane_neutral/sample").status_code, 403)
        self.c.force_authenticate(self.dialer)  # picks voices for campaigns
        self.assertEqual(self.c.get("/api/ai/voices").status_code, 200)

    @mock.patch("aicalls.providers.requests.get")
    def test_no_key_uses_presets(self, get):
        j = self.c.get("/api/ai/voices").json()
        self.assertEqual(j["source"], "presets")
        self.assertIn("gb_jane_neutral", [v["id"] for v in j["voices"]])
        get.assert_not_called()

    @mock.patch("aicalls.providers.requests.get")
    def test_lists_mistral_voices_paged_and_cached(self, get):
        self.set_key()
        page1 = {"items": [{"id": "v1", "name": "Ann", "slug": "gb_ann", "languages": ["en-GB"], "gender": "female", "tags": ["calm"], "type": "preset", "user_id": None}],
                 "total": 2, "page": 1, "page_size": 1, "total_pages": 2}
        page2 = {"items": [{"id": "v2", "name": "Mine", "type": "custom", "user_id": "u1"}], "total": 2}
        get.side_effect = [resp(200, page1), resp(200, page2)]
        j = self.c.get("/api/ai/voices").json()
        self.assertEqual(j["source"], "mistral")
        self.assertEqual([v["id"] for v in j["voices"]], ["v1", "v2"])
        self.assertEqual(j["voices"][0]["languages"], ["en-GB"])
        self.assertTrue(j["voices"][1]["custom"])
        self.assertEqual(get.call_args_list[0].args[0], "https://api.mistral.ai/v1/audio/voices")
        self.assertEqual(get.call_args_list[0].kwargs["headers"], {"Authorization": f"Bearer {MISTRAL}"})
        self.assertEqual(get.call_args_list[1].kwargs["params"]["offset"], 1)
        self.c.get("/api/ai/voices")  # served from the cache
        self.assertEqual(get.call_count, 2)

    @mock.patch("aicalls.providers.requests.get")
    def test_falls_back_to_presets_when_mistral_fails(self, get):
        self.set_key()
        get.side_effect = requests.ConnectionError("down")
        j = self.c.get("/api/ai/voices?refresh=1").json()
        self.assertEqual(j["source"], "presets")
        self.assertIn("Couldn't reach Mistral", j["error"])
        get.side_effect = None
        get.return_value = resp(401)
        j = self.c.get("/api/ai/voices?refresh=1").json()
        self.assertEqual((j["source"], j["error"]), ("presets", "Mistral didn't accept the API key."))

    def test_make_default(self):
        j = self.c.post("/api/ai/voices/default", {"id": "gb_jane_neutral", "name": "Jane"}, format="json").json()
        self.assertEqual(j["defaultVoice"], {"id": "gb_jane_neutral", "name": "Jane"})
        self.assertEqual(AISettings.load().default_voice_id, "gb_jane_neutral")
        self.assertEqual(self.c.post("/api/ai/voices/default", {"id": "../etc"}, format="json").status_code, 400)

    @mock.patch("aicalls.providers.requests.post")
    def test_sample_is_made_once_then_cached(self, post):
        self.set_key()
        audio = b"ID3fake-mp3-bytes"
        post.return_value = resp(200, {"audio_data": base64.b64encode(audio).decode()})
        with override_settings(AI_MEDIA_DIR=self.tmp, MISTRAL_TTS_MODEL="voxtral-mini-tts-3-0"):
            r = self.c.get("/api/ai/voices/gb_jane_neutral/sample")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r["Content-Type"], "audio/mpeg")
            self.assertEqual(b"".join(r.streaming_content), audio)
            body = post.call_args.kwargs["json"]
            self.assertEqual(post.call_args.args[0], "https://api.mistral.ai/v1/audio/speech")
            self.assertEqual((body["voice_id"], body["model"], body["response_format"]), ("gb_jane_neutral", "voxtral-mini-tts-3-0", "mp3"))
            r = self.c.get("/api/ai/voices/gb_jane_neutral/sample")
            self.assertEqual(b"".join(r.streaming_content), audio)
            self.assertEqual(post.call_count, 1)  # second play came from disk
            self.assertTrue(P.sample_path("gb_jane_neutral").exists())
            self.c.force_authenticate(self.dialer)
            self.assertEqual(self.c.get("/api/ai/voices/gb_jane_neutral/sample").status_code, 200)
            self.assertEqual(post.call_count, 1)
            # another voice, or another model, is a new sample
            self.c.get("/api/ai/voices/voice_478/sample")
            self.assertEqual(post.call_count, 2)
        with override_settings(AI_MEDIA_DIR=self.tmp, MISTRAL_TTS_MODEL="voxtral-mini-tts-9"):
            self.c.get("/api/ai/voices/gb_jane_neutral/sample")
            self.assertEqual(post.call_count, 3)

    @mock.patch("aicalls.providers.requests.post")
    def test_sample_errors(self, post):
        with override_settings(AI_MEDIA_DIR=self.tmp):
            r = self.c.get("/api/ai/voices/gb_jane_neutral/sample")
            self.assertEqual(r.status_code, 400)
            self.assertIn("Add a Mistral API key", r.json()["detail"])
            self.set_key()
            post.return_value = resp(422, {"detail": [{"msg": "Voice not found"}]})
            r = self.c.get("/api/ai/voices/nope/sample")
            self.assertEqual(r.status_code, 400)
            self.assertIn("Voice not found", r.json()["detail"])
            self.assertEqual(self.c.get("/api/ai/voices/bad%20id/sample").status_code, 400)
            self.assertFalse(P.sample_path("nope").exists())


class CampaignAITests(TestCase):
    def setUp(self):
        self.camp = DialerCampaign.objects.create(name="Test")
        self.owner = User.objects.create_user("own", password="x", role="owner")
        self.admin = User.objects.create_user("boss", password="x", role="admin")
        self.dialer = User.objects.create_user("dialer", password="x", role="manager", perms=["dialer"])
        self.rep = User.objects.create_user("rep", password="x", role="rep")
        self.c = APIClient()
        self.url = f"/api/dialer/campaigns/{self.camp.id}"

    def test_defaults(self):
        c = DialerCampaign.objects.get(pk=self.camp.pk)
        self.assertFalse(c.ai_enabled)
        self.assertTrue(c.ai_consent_only)
        self.assertEqual((c.ai_transfer_to, c.ai_max_minutes), ("agents", 5))

    def test_dialer_access_can_save_ai_settings(self):
        self.c.force_authenticate(self.dialer)
        body = {"ai_enabled": True, "ai_voice_id": "gb_jane_neutral", "ai_voice_name": "Jane", "ai_opening_line": "Hi {{contact.first_name}}",
                "ai_script": "Be brief.", "ai_goal": "Book a callback", "ai_transfer_to": "number", "ai_transfer_number": "(902) 555-0142",
                "ai_max_minutes": 7}
        r = self.c.patch(self.url, body, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        j = r.json()
        self.assertTrue(j["ai_enabled"])
        self.assertEqual((j["ai_voice_id"], j["ai_goal"], j["ai_max_minutes"]), ("gb_jane_neutral", "Book a callback", 7))
        self.assertEqual(j["ai_transfer_number"], "+19025550142")
        self.assertTrue(j["ai_consent_only"])

    def test_no_dialer_access_cannot_change(self):
        self.c.force_authenticate(self.rep)
        self.assertEqual(self.c.patch(self.url, {"ai_enabled": True}, format="json").status_code, 403)
        self.assertFalse(DialerCampaign.objects.get(pk=self.camp.pk).ai_enabled)

    def test_validation(self):
        self.c.force_authenticate(self.admin)
        for bad in ({"ai_transfer_to": "robot"}, {"ai_max_minutes": 0}, {"ai_max_minutes": 61}, {"ai_voice_id": "a b"},
                    {"ai_transfer_to": "number", "ai_transfer_number": ""}, {"ai_transfer_number": "hello"}):
            self.assertEqual(self.c.patch(self.url, bad, format="json").status_code, 400, bad)

    def test_only_owner_turns_off_consent(self):
        for u in (self.admin, self.dialer):
            self.c.force_authenticate(u)
            self.assertEqual(self.c.patch(self.url, {"ai_consent_only": False}, format="json").status_code, 403)
        self.assertTrue(DialerCampaign.objects.get(pk=self.camp.pk).ai_consent_only)
        self.c.force_authenticate(self.owner)
        self.assertEqual(self.c.patch(self.url, {"ai_consent_only": False}, format="json").status_code, 200)
        self.assertFalse(DialerCampaign.objects.get(pk=self.camp.pk).ai_consent_only)
        self.c.force_authenticate(self.dialer)  # anyone with dialer access can turn it back on
        self.assertEqual(self.c.patch(self.url, {"ai_consent_only": True}, format="json").status_code, 200)
