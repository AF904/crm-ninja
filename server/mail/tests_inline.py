"""Embedded (inline CID) pictures: marked images travel inside the email, everything else stays linked."""
import email
import email.policy
from unittest import mock

from django.test import TestCase, override_settings

from core.models import User
from mail import inline, providers
from mail.models import MailAccount

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def fake_fetch(table):
    def f(url):
        data = table.get(url)
        sub = inline.kind_of(data or b"")
        return (data, sub) if data and sub else None
    return f


class EmbedTests(TestCase):
    def setUp(self):
        inline._cache.clear()

    def test_only_marked_images_are_embedded(self):
        html = ('<p><img data-embed src="https://x.com/logo.png" alt="Biller Bolt"></p>'
                '<img src="https://x.com/photo.jpg"><img data-embed src="https://x.com/logo.png">')
        with mock.patch("mail.inline.fetch", side_effect=fake_fetch({"https://x.com/logo.png": PNG, "https://x.com/photo.jpg": JPG})):
            out, parts = inline.embed(html)
        self.assertEqual(len(parts), 1, "the same logo twice is carried once")
        cid = parts[0]["cid"][1:-1]
        self.assertEqual(out.count(f'src="cid:{cid}"'), 2)
        self.assertIn('src="https://x.com/photo.jpg"', out)
        self.assertEqual(parts[0]["name"], "logo.png")
        self.assertEqual(parts[0]["subtype"], "png")

    def test_unfetchable_or_unsupported_stays_linked(self):
        html = '<img data-embed src="https://x.com/logo.svg"><img data-embed src="https://x.com/gone.png">'
        with mock.patch("mail.inline.fetch", side_effect=fake_fetch({"https://x.com/logo.svg": b"<svg/>"})):
            out, parts = inline.embed(html)
        self.assertEqual(parts, [])
        self.assertEqual(out, html)

    def test_no_marked_images_is_untouched(self):
        self.assertEqual(inline.embed('<img src="https://x.com/a.png">'), ('<img src="https://x.com/a.png">', []))

    def test_private_addresses_are_never_fetched(self):
        for url in ["http://127.0.0.1/a.png", "http://localhost/a.png", "http://10.0.0.5/a.png", "file:///etc/passwd", "ftp://x.com/a.png"]:
            with mock.patch("urllib.request.OpenerDirector.open") as op:
                self.assertIsNone(inline.fetch(url), url)
                op.assert_not_called()

    def test_too_big_is_not_embedded(self):
        with mock.patch("mail.inline._public_host", return_value=True), \
                mock.patch("mail.inline._download", return_value=PNG + b"\x00" * inline.MAX_BYTES):
            self.assertIsNone(inline.fetch("https://x.com/huge.png"))

    def test_download_is_cached_for_a_blast(self):
        with mock.patch("mail.inline._download", return_value=PNG) as dl:
            for _ in range(5):
                self.assertEqual(inline.fetch("https://x.com/logo.png"), (PNG, "png"))
        self.assertEqual(dl.call_count, 1)

    @override_settings(PUBLIC_URL="https://crm.example.com")
    def test_library_pictures_are_read_from_disk(self):
        import tempfile, os
        from mail.models import LibraryItem
        with tempfile.TemporaryDirectory() as d, override_settings(MAIL_FILES_DIR=d):
            os.makedirs(os.path.join(d, "library"))
            with open(os.path.join(d, "library", "logo.png"), "wb") as fh:
                fh.write(PNG)
            i = LibraryItem.objects.create(kind="image", title="Logo", file="library/logo.png")
            with mock.patch("mail.inline._download") as dl:
                self.assertEqual(inline.fetch(f"https://crm.example.com/e/l/{i.token}"), (PNG, "png"))
            dl.assert_not_called()


class SendWithEmbeddedTests(TestCase):
    HTML = '<p>Hi</p><img data-embed src="https://x.com/logo.png" alt="Biller Bolt">'

    def setUp(self):
        inline._cache.clear()
        u = User.objects.create_user("own", password="x", role="owner")
        self.smtp = MailAccount.objects.create(user=u, provider="other", email="a@x.com", smtp_host="smtp.x.com")
        self.mg = MailAccount.objects.create(user=u, provider="mailgun", email="a@mg.x.com", mailgun_domain="mg.x.com")
        self.mg.secret = "key"
        self.mg.save()

    def parse(self, raw):
        return email.message_from_bytes(raw, policy=email.policy.default)

    def check_structure(self, m, attachment=False):
        self.assertEqual(m.get_content_type(), "multipart/mixed" if attachment else "multipart/alternative")
        alt = m.get_payload()[0] if attachment else m
        text, related = alt.get_payload()
        self.assertEqual(related.get_content_type(), "multipart/related")
        html, img = related.get_payload()
        cid = img["Content-ID"].strip("<>")
        self.assertIn(f'src="cid:{cid}"', html.get_content())
        self.assertEqual(img.get_content_type(), "image/png")
        self.assertEqual(img.get_content_disposition(), "inline")
        self.assertEqual(img.get_content(), PNG)

    def test_smtp_carries_the_logo(self):
        sent = []
        smtp = mock.MagicMock()
        smtp.send_message.side_effect = lambda m, **k: sent.append(m.as_bytes())
        with mock.patch("mail.inline.fetch", side_effect=fake_fetch({"https://x.com/logo.png": PNG})), \
                mock.patch("mail.providers._smtp", return_value=smtp):
            providers.send(self.smtp, to=["b@y.com"], cc=[], bcc=[], subject="Hours", html=self.HTML, text="Hi")
        self.check_structure(self.parse(sent[0]))

    def test_mailgun_sends_whole_message_with_logo_and_attachment(self):
        import os, tempfile
        bodies = []

        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{"id":"<x@mg>"}'

        def opener(req, timeout=None):
            bodies.append((req.full_url, req.data))
            return R()
        with tempfile.TemporaryDirectory() as d, override_settings(MAIL_FILES_DIR=d):
            with open(os.path.join(d, "a.pdf"), "wb") as fh:
                fh.write(b"%PDF-1.4")
            with mock.patch("mail.inline.fetch", side_effect=fake_fetch({"https://x.com/logo.png": PNG})), \
                    mock.patch("urllib.request.urlopen", side_effect=opener):
                providers.send(self.mg, to=["b@y.com"], cc=[], bcc=["c@y.com"], subject="Hours", html=self.HTML, text="Hi",
                               files=[{"name": "a.pdf", "path": "a.pdf", "type": "application/pdf"}])
        url, body = bodies[0]
        self.assertTrue(url.endswith("/mg.x.com/messages.mime"))
        raw = body.split(b'filename="message.mime"\r\nContent-Type: message/rfc822\r\n\r\n', 1)[1].rsplit(b"\r\n--", 1)[0]
        self.assertNotIn(b"c@y.com", raw, "Bcc stays out of the message headers")
        self.check_structure(self.parse(raw), attachment=True)

    def test_mailgun_without_embedded_pictures_still_uses_the_simple_api(self):
        with mock.patch("mail.providers._mailgun", return_value={"id": "<x@mg>"}) as mg:
            providers.send(self.mg, to=["b@y.com"], cc=[], bcc=[], subject="Hours", html='<img src="https://x.com/logo.png">', text="Hi")
        self.assertTrue(mg.call_args[0][2].endswith("/messages"))
