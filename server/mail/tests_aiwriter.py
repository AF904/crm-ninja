"""AI email writer: cleaning what the AI wrote, building the email, settings and keys, the library, approvals
(sending as a blast), auto plans on a schedule, and the web-page reader's guard against private addresses."""
import datetime
import shutil
import tempfile
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import Record, User
from mail import aiwriter as W
from mail import engine
from mail.models import AIDraft, AutoPlan, Campaign, Enrollment, LibraryItem, MailAccount, MailSettings, Message, WriterSettings

AI_OUT = {"subjects": ["Keep 100% of every sale", "Second", "Third"], "preheader": "Free setup until Jan 15",
          "blocks": [{"t": "heading", "text": "Hi <script>alert(1)</script>{{contact.first_name|there}}"},
                     {"t": "text", "html": '<p onclick="x()">Save <b>more</b> {{lead.revenue|today}} <a href="javascript:bad()">x</a> <a href="https://ok.com">ok</a></p>'},
                     {"t": "image", "query": "shop owner"},
                     {"t": "button", "label": "Book a call", "url": "javascript:alert(1)"},
                     {"t": "nonsense", "text": "dropped"}]}


def fake_ai(*a, **kw):
    return dict(AI_OUT)


class Base(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("boss", password="x", role="owner", email="boss@example.com")
        self.mgr = User.objects.create_user("mgr", password="x", role="manager", email="mgr@example.com")
        self.rep = User.objects.create_user("rep", password="x", role="rep", email="rep@example.com")
        self.box = MailAccount.objects.create(user=self.owner, provider="other", email="boss@example.com", daily_limit=1000)
        s = MailSettings.get()
        s.mailing_address = "1 Main St"
        s.save()
        for i in range(4):
            Record.objects.create(collection="leads", rid=f"L{i}", data={"name": f"Lead {i}", "owner": str(self.owner.pk),
                                                                         "contacts": [{"name": "Pat", "email": f"p{i}@example.com"}]})
        ws = WriterSettings.load()
        ws.set_key("openai", "sk-test-1234567890abcd")
        ws.save()
        self.c = APIClient()
        self.c.force_authenticate(self.owner)

    def as_(self, u):
        self.c.force_authenticate(u)
        return self.c


class CleaningTests(TestCase):
    def test_html_is_cleaned_and_unknown_merge_fields_fall_back(self):
        out = W.clean_html('<p onclick="x()">Hi <script>alert(1)</script><b>you</b> {{lead.revenue|soon}} {{contact.first_name|there}} '
                           '<a href="javascript:x()">a</a><a href="https://ok.com" style="x">b</a></p>')
        self.assertNotIn("script", out)
        self.assertNotIn("onclick", out)
        self.assertNotIn("javascript", out)
        self.assertIn('<a href="https://ok.com">b</a>', out)
        self.assertIn("soon", out)
        self.assertIn("{{contact.first_name|there}}", out)

    def test_design_uses_builder_blocks_and_signature(self):
        with mock.patch.object(W, "search_images", return_value=[{"url": "https://img/x.jpg", "title": "Shop", "credit": "Ann · CC BY · Openverse", "thumb": "", "source_url": ""}]):
            ds = W.build_design(AI_OUT, dict(W.DEF_STYLE), [], WriterSettings(image_service="openverse"))
        types = [b["t"] for b in ds["blocks"]]
        self.assertEqual(types, ["heading", "text", "image", "button", "sig", "text"])  # last: photo credit
        self.assertEqual(ds["blocks"][3]["d"]["url"], "https://")  # javascript: link dropped
        self.assertIn("Ann", ds["blocks"][-1]["d"]["html"])
        html = W.design_html(ds)
        self.assertIn("<!--crm-footer-->", html)
        self.assertIn("{{user.signature}}", html)

    def test_library_image_is_used_before_a_search(self):
        img = LibraryItem.objects.create(kind="image", title="Team", url="https://cdn.example.com/team.jpg")
        with mock.patch.object(W, "search_images") as s:
            ds = W.build_design({"blocks": [{"t": "image", "query": "anything"}]}, dict(W.DEF_STYLE), [img], WriterSettings())
        s.assert_not_called()
        self.assertEqual(ds["blocks"][0]["d"]["src"], "https://cdn.example.com/team.jpg")

    def test_theme_colors_only_take_hex(self):
        bg = LibraryItem(kind="background", data={"bg": "#112233", "link": "red;background:url(x)"})
        st = W.theme_style(bg)
        self.assertEqual(st["bg"], "#112233")
        self.assertEqual(st["link"], W.DEF_STYLE["link"])


class SettingsTests(Base):
    def test_keys_are_never_sent_back_and_only_admins_change_them(self):
        j = self.c.get("/api/aiw/settings").json()
        self.assertTrue(j["keys"]["openai"]["has"])
        self.assertNotIn("sk-test", str(j))
        self.assertTrue(j["ready"])
        r = self.as_(self.mgr).put("/api/aiw/settings", {"keys": {"openai": "sk-evil"}}, format="json")
        self.assertEqual(r.status_code, 403)
        self.as_(self.owner).put("/api/aiw/settings", {"text_service": "gemini", "keys": {"gemini": "g-key"}, "brand_voice": "Friendly"}, format="json")
        ws = WriterSettings.load()
        self.assertEqual((ws.text_service, ws.get_key("gemini"), ws.brand_voice), ("gemini", "g-key", "Friendly"))
        self.assertNotIn("g-key", str(ws.keys_enc))


class LibraryTests(Base):
    def test_add_edit_and_visibility(self):
        r = self.c.post("/api/aiw/library", {"kind": "instruction", "title": "Tone", "text": "Be brief", "shared": False}, format="json")
        iid = r.json()["id"]
        self.assertEqual(self.as_(self.rep).get("/api/aiw/library").json(), [])  # private to its owner
        self.assertEqual(self.as_(self.rep).put(f"/api/aiw/library/{iid}", {"title": "x"}, format="json").status_code, 404)
        self.as_(self.owner).put(f"/api/aiw/library/{iid}", {"shared": True}, format="json")
        self.assertEqual(len(self.as_(self.rep).get("/api/aiw/library").json()), 1)
        self.assertEqual(self.c.put(f"/api/aiw/library/{iid}", {"title": "x"}, format="json").status_code, 403)

    def test_image_needs_an_https_address_or_upload(self):
        r = self.c.post("/api/aiw/library", {"kind": "image", "title": "X", "url": "http://insecure/x.jpg"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_bulk_upload_asks_the_ai_to_name_and_describe_it(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        tmp = tempfile.mkdtemp()
        try:
            with override_settings(MAIL_FILES_DIR=tmp):
                got = {"title": "Nuvei logo on navy", "text": "Nuvei wordmark on a navy background", "tags": "Logo, brand, logo"}
                with mock.patch.object(W, "ask_ai", return_value=got) as ai:
                    r = self.c.post("/api/aiw/library", {"file": SimpleUploadedFile("IMG_0042.png", b"\x89PNG\r\n", "image/png"), "suggest": "1"})
                self.assertEqual(r.status_code, 200, r.content)
                j = r.json()
                self.assertTrue(j["ai"])
                self.assertEqual((j["title"], j["tags"]), ("Nuvei logo on navy", "logo, brand"))
                self.assertEqual(ai.call_args.kwargs["image"][0], "image/png")
                with mock.patch.object(W, "ask_ai", side_effect=W.WriterError("no credit")):
                    r = self.c.post("/api/aiw/library", {"file": SimpleUploadedFile("team.png", b"\x89PNG\r\n", "image/png"), "suggest": "1"})
                self.assertEqual(r.status_code, 200)  # still saved, named after the file
                self.assertEqual((r.json()["title"], r.json()["ai_error"]), ("team", "no credit"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_uploaded_image_is_served_publicly_and_svg_is_refused(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        tmp = tempfile.mkdtemp()
        try:
            with override_settings(MAIL_FILES_DIR=tmp):
                bad = self.c.post("/api/aiw/library", {"file": SimpleUploadedFile("x.svg", b"<svg/>", "image/svg+xml")})
                self.assertEqual(bad.status_code, 400)
                r = self.c.post("/api/aiw/library", {"file": SimpleUploadedFile("team.png", b"\x89PNG\r\n", "image/png")})
                self.assertEqual(r.status_code, 200, r.content)
                url = r.json()["url"]
                self.assertIn("/e/l/", url)
                anon = APIClient().get(url[url.index("/e/l/"):])
                self.assertEqual(anon.status_code, 200)
                self.assertEqual(anon["Content-Type"], "image/png")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@mock.patch.object(W, "search_images", return_value=[])
@mock.patch.object(W, "ask_ai", side_effect=fake_ai)
class WriteAndApproveTests(Base):
    def test_generate_saves_a_draft(self, ai, imgs):
        r = self.c.post("/api/aiw/generate", {"prompt": "Holiday promo"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["status"], "draft")
        self.assertEqual(d["subject"], "Keep 100% of every sale")
        self.assertIn("Free setup until Jan 15", d["html"])  # preheader
        self.assertNotIn("<script", d["html"])

    def test_viewers_cannot_write(self, ai, imgs):
        v = User.objects.create_user("v", password="x", role="viewer")
        self.assertEqual(self.as_(v).post("/api/aiw/generate", {"prompt": "x"}, format="json").status_code, 403)

    def test_service_errors_come_back_readable(self, ai, imgs):
        ai.side_effect = W.WriterError("The service refused the key (401).")
        r = self.c.post("/api/aiw/generate", {"prompt": "x"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("refused the key", r.json()["detail"])

    def propose(self, reviewers):
        did = self.c.post("/api/aiw/generate", {"prompt": "Promo"}, format="json").json()["id"]
        r = self.c.post(f"/api/aiw/drafts/{did}/propose", {"reviewers": reviewers, "audience": {"group": "g1", "group_name": "Hot leads"}, "account": self.box.pk}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return did, r.json()

    def test_propose_emails_the_reviewers(self, ai, imgs):
        did, j = self.propose([self.mgr.pk])
        self.assertEqual(j["status"], "proposed")
        self.assertEqual(j["emailed"], 1)
        m = Message.objects.get(folder="outbox", subject__startswith="Approve?")
        self.assertEqual(m.to, ["mgr@example.com"])
        self.assertIn(f"#email/ai/review/{did}", m.html)
        self.assertIn("Alex", m.html)  # filled in for a sample contact
        self.assertEqual(self.as_(self.mgr).get("/api/mail/meta").json()["ai_approvals"], 1)

    def test_approve_sends_a_blast_to_the_group(self, ai, imgs):
        did, _ = self.propose([self.mgr.pk])
        r = self.as_(self.mgr).post(f"/api/aiw/drafts/{did}/approve", {"lead_ids": ["L0", "L1", "L2"], "subject": "Second"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["added"], 3)
        d = AIDraft.objects.get(pk=did)
        self.assertEqual((d.status, d.subject, d.decided_by), ("approved", "Second", self.mgr))
        c = Campaign.objects.get(pk=d.campaign_id)
        self.assertEqual((c.kind, c.send_mode, c.status), ("blast", "now", "running"))
        self.assertEqual(c.steps[0]["subject"], "Second")
        self.assertEqual(c.audience["groups"][0]["name"], "Hot leads")
        engine.process_campaigns()
        self.assertEqual(Message.objects.filter(campaign=c).count(), 3)
        again = self.c.post(f"/api/aiw/drafts/{did}/approve", {"lead_ids": ["L3"]}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_reps_cannot_approve_and_others_cannot_see(self, ai, imgs):
        did, _ = self.propose([self.mgr.pk])
        self.assertEqual(self.as_(self.rep).get(f"/api/aiw/drafts/{did}").status_code, 404)
        self.assertEqual(self.as_(self.rep).post(f"/api/aiw/drafts/{did}/approve", {"lead_ids": ["L0"]}, format="json").status_code, 404)
        d = AIDraft.objects.get(pk=did)
        d.reviewers = [self.rep.pk]
        d.save()
        self.assertEqual(self.as_(self.rep).post(f"/api/aiw/drafts/{did}/approve", {"lead_ids": ["L0"]}, format="json").status_code, 403)
        self.assertFalse(Campaign.objects.exists())

    def test_approve_with_nobody_reachable_creates_nothing(self, ai, imgs):
        did, _ = self.propose([self.mgr.pk])
        r = self.as_(self.mgr).post(f"/api/aiw/drafts/{did}/approve", {"lead_ids": ["nope"]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Campaign.objects.exists())
        self.assertEqual(AIDraft.objects.get(pk=did).status, "proposed")

    def test_reject_and_rewrite(self, ai, imgs):
        did, _ = self.propose([self.mgr.pk])
        self.as_(self.mgr).post(f"/api/aiw/drafts/{did}/reject", {"feedback": "Too long"}, format="json")
        self.assertEqual(AIDraft.objects.get(pk=did).status, "rejected")
        r = self.c.post(f"/api/aiw/drafts/{did}/redo", {"feedback": "Shorter"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("Shorter", ai.call_args[0][2])  # the change request went to the AI
        self.assertIn("previous_draft", ai.call_args[0][2])


@mock.patch.object(W, "search_images", return_value=[])
@mock.patch.object(W, "ask_ai", side_effect=fake_ai)
class AutoPlanTests(Base):
    def make(self, **kw):
        body = {"name": "Weekly tips", "topics": "Checkout tips\nChargebacks", "brief": "A useful tip", "every_days": 3, "at_hour": 9,
                "audience": {"group": "g1", "group_name": "Stores"}, "reviewers": [self.mgr.pk], "account": self.box.pk, **kw}
        r = self.c.post("/api/aiw/plans", body, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return AutoPlan.objects.get(pk=r.json()["id"])

    def test_only_managers_make_plans_and_days_are_limited(self, ai, imgs):
        self.assertEqual(self.as_(self.rep).post("/api/aiw/plans", {"name": "x"}, format="json").status_code, 403)
        self.as_(self.owner)
        self.assertEqual(self.make(every_days=999).every_days, 365)
        self.assertEqual(self.make(every_days=0).every_days, 7)  # 0 or blank: the default

    def test_tick_writes_next_topic_rotates_and_reschedules(self, ai, imgs):
        p = self.make()
        self.assertIsNotNone(p.next_run)
        p.next_run = timezone.now() - datetime.timedelta(minutes=1)
        p.save()
        W.tick()
        p.refresh_from_db()
        d = AIDraft.objects.get(plan=p)
        self.assertEqual((d.status, d.topic), ("proposed", "Checkout tips"))
        self.assertIn("Topic for this email: Checkout tips", ai.call_args[0][2])
        self.assertEqual(p.topic_index, 1)
        self.assertEqual(timezone.localtime(p.next_run).hour, 9)
        self.assertEqual((timezone.localtime(p.next_run).date() - timezone.localdate()).days, 3)
        self.assertTrue(Message.objects.filter(subject__startswith="Approve?", to=["mgr@example.com"]).exists())
        W.tick()  # not due again yet
        self.assertEqual(AIDraft.objects.filter(plan=p).count(), 1)
        self.assertEqual(W.next_topic(p), "Chargebacks")

    def test_paused_plans_do_nothing_and_failures_are_kept(self, ai, imgs):
        p = self.make(status="paused")
        AutoPlan.objects.filter(pk=p.pk).update(next_run=timezone.now() - datetime.timedelta(hours=1))
        W.tick()
        self.assertFalse(AIDraft.objects.exists())
        AutoPlan.objects.filter(pk=p.pk).update(status="active")
        ai.side_effect = W.WriterError("No credit left")
        W.tick()
        p.refresh_from_db()
        self.assertEqual(p.last_error, "No credit left")
        self.assertEqual(AIDraft.objects.get(plan=p).status, "failed")

    def test_write_one_now(self, ai, imgs):
        p = self.make()
        r = self.c.post(f"/api/aiw/plans/{p.pk}/run", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["draft"]["status"], "proposed")


class PageReaderTests(TestCase):
    def test_private_and_local_addresses_are_refused(self):
        for url in ["http://127.0.0.1/admin", "http://localhost:8090/", "http://169.254.169.254/latest/meta-data", "file:///etc/passwd",
                    "http://10.0.0.5/"]:
            with self.assertRaises(W.WriterError, msg=url):
                W.fetch_page(url)

    def test_research_reports_errors_without_failing(self):
        ws = WriterSettings(web_service="none")
        sources, errors = W.research(ws, query="", urls=["http://127.0.0.1/"])
        self.assertEqual(sources, [])
        self.assertEqual(len(errors), 1)
