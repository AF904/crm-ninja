from unittest import mock

import requests
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import AuditLog, User
from .models import AISettings, mask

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
        self.helper = User.objects.create_user("helper", password="x", role="rep", perms=["ai"])
        self.c = APIClient()

    def as_(self, u):
        self.c.force_authenticate(u)

    def test_permission_gating(self):
        self.as_(self.rep)
        self.assertEqual(self.c.get("/api/ai/settings").status_code, 403)
        self.assertEqual(self.c.post("/api/ai/settings", {"mistralKey": MISTRAL}, format="json").status_code, 403)
        self.assertEqual(self.c.post("/api/ai/settings/test/mistral").status_code, 403)
        self.assertEqual(AISettings.load().mistral_api_key, "")
        self.as_(self.helper)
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
