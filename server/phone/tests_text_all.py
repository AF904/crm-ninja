"""Bulk text: the first number per lead, or every number on file (every contact, main and other phones)."""
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Record, User
from phone.models import LineType


class TextAllNumbersTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_user("boss", password="x", role="owner")
        Record.objects.create(collection="leads", rid="L1", owner=self.boss, data={"name": "Rio Linda Gas", "contacts": [
            {"name": "Store", "phone": "+19169915421"},
            {"name": "Bailey", "phone": "+14088050108", "otherPhones": ["+19165550101", "(916) 991-5421"]}]})  # last one repeats Store's
        self.c = APIClient()
        self.c.force_authenticate(self.boss)
        self.sent = []
        p = mock.patch("phone.services.send_sms", side_effect=lambda u, to, body, *a, **k: self.sent.append((to, body)))
        p.start()
        self.addCleanup(p.stop)

    def send(self, **extra):
        return self.c.post("/api/phone/sms/bulk", {"leadIds": ["L1"], "body": "Hi {{first_name}}", **extra}, format="json").json()

    def test_first_number_only_by_default(self):
        r = self.send()
        self.assertEqual(r["queued"], 1)
        self.assertEqual(self.sent, [("+19169915421", "Hi Store")])

    def test_every_number_in_contact_order_once_each(self):
        r = self.send(allNumbers=True)
        self.assertEqual(r["queued"], 3)
        self.assertEqual(self.sent, [("+19169915421", "Hi Store"), ("+14088050108", "Hi Bailey"), ("+19165550101", "Hi Bailey")])

    def test_known_landlines_skipped(self):
        LineType.objects.create(number="+19169915421", type="landline")
        r = self.send(allNumbers=True)
        self.assertEqual([t for t, _ in self.sent], ["+14088050108", "+19165550101"])
        self.assertEqual(len(r["skipped"]), 1)

    def test_landlines_kept_when_asked(self):
        LineType.objects.create(number="+19169915421", type="landline")
        self.send(allNumbers=True, skipLandlines=False)
        self.assertEqual(len(self.sent), 3)
