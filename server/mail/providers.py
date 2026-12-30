"""Talking to mail servers: SMTP and Mailgun for sending, IMAP for receiving."""
import base64
import email
import imaplib
import json
import os
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.policy import default as default_policy
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parseaddr, parsedate_to_datetime

TIMEOUT = 30


class MailError(Exception):
    pass


def addr_list(values):
    """['Ann <a@x.com>', 'b@y.com'] -> clean list of 'Name <email>' strings."""
    out = []
    for name, addr in getaddresses([v for v in values or [] if v]):
        if addr and "@" in addr:
            out.append(formataddr((name, addr)) if name else addr)
    return out


def bare(values):
    return [parseaddr(v)[1].lower() for v in values or [] if parseaddr(v)[1]]


def file_path(f):
    """Where an attachment ({name,path,size,type}) is kept on disk; None when it's missing."""
    import os
    from django.conf import settings
    p = os.path.normpath(os.path.join(settings.MAIL_FILES_DIR, f.get("path") or ""))
    if not p.startswith(os.path.normpath(settings.MAIL_FILES_DIR)) or not os.path.isfile(p):
        return None
    return p


def build_mime(account, *, to, cc, bcc, subject, html, text, in_reply_to="", references="", headers=None, message_id=None, files=None, inline=None):
    m = EmailMessage()
    domain = account.email.split("@")[-1]
    m["Message-ID"] = message_id or make_msgid(domain=domain)
    m["Date"] = formatdate(localtime=True)
    m["From"] = formataddr((account.from_name, account.email)) if account.from_name else account.email
    m["To"] = ", ".join(to)
    if cc:
        m["Cc"] = ", ".join(cc)
    if account.reply_to:
        m["Reply-To"] = account.reply_to
    m["Subject"] = subject or ""
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
    if references:
        m["References"] = references
    for k, v in (headers or {}).items():
        m[k] = v
    m.set_content(text or " ")
    m.add_alternative(html or "<p></p>", subtype="html")
    if inline:  # pictures carried in the email (see inline.py): text / (html + pictures), so they show without downloading
        part = m.get_payload()[-1]
        for im in inline:
            part.add_related(im["data"], maintype="image", subtype=im["subtype"], cid=im["cid"],
                             disposition="inline", filename=im["name"])
    for f in files or []:
        p = file_path(f)
        if not p:
            raise MailError(f"The attachment {f.get('name') or ''} is missing. Remove it and attach it again.")
        maintype, _, subtype = (f.get("type") or "application/octet-stream").partition("/")
        with open(p, "rb") as fh:
            m.add_attachment(fh.read(), maintype=maintype or "application", subtype=subtype or "octet-stream", filename=f.get("name") or "file")
    return m


def _ctx(account):
    ctx = ssl.create_default_context()
    if getattr(account, "tls_skip_verify", False):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _smtp(account):
    ctx = _ctx(account)
    if account.smtp_security == "ssl":
        s = smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, timeout=TIMEOUT, context=ctx)
    else:
        s = smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=TIMEOUT)
        s.ehlo()
        if account.smtp_security == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
    pw = account.smtp_secret
    if pw:
        s.login(account.smtp_username or account.username or account.email, pw)
    return s


def friendly(e):
    msg = str(e)
    if isinstance(e, smtplib.SMTPAuthenticationError) or "AUTHENTICATIONFAILED" in msg.upper() or "Invalid credentials" in msg:
        return ("The mail server rejected the username or password. For Gmail and Microsoft 365, use an app password "
                "(your normal password won't work when 2-step verification is on).")
    if "CERTIFICATE_VERIFY_FAILED" in msg:
        return ("The mail server's security certificate isn't trusted (" + ("self-signed" if "self-signed" in msg or "self signed" in msg else "it doesn't match the server name") +
                "). Use the server name your host gives you (often like server123.yourhost.com), or edit this account and tick "
                "\"My mail server uses its own certificate\".")
    if isinstance(e, (TimeoutError, OSError)) and "timed out" in msg:
        return "Couldn't reach the mail server (timed out). Check the server name and port."
    return msg[:500] or e.__class__.__name__


def send(account, **kw):
    """Send one email. Returns the Message-ID header used."""
    from . import inline
    kw["html"], kw["inline"] = inline.embed(kw.get("html") or "")
    if account.provider == "mailgun":
        return send_mailgun(account, **kw)
    m = build_mime(account, **kw)
    rcpt = bare(kw.get("to")) + bare(kw.get("cc")) + bare(kw.get("bcc"))
    try:
        s = _smtp(account)
        try:
            s.send_message(m, from_addr=account.email, to_addrs=rcpt)
        finally:
            try:
                s.quit()
            except Exception:
                pass
    except Exception as e:
        raise MailError(friendly(e))
    if account.provider == "other" and account.imap_host and account.sent_folder:
        try:  # Gmail and Microsoft keep their own copy; other hosts need one put in Sent.
            im = _imap(account)
            im.append(_q(account.sent_folder), "\\Seen", imaplib.Time2Internaldate(time.time()), m.as_bytes())
            im.logout()
        except Exception:
            pass
    return m["Message-ID"]


def _mailgun_base(account):
    host = "api.eu.mailgun.net" if account.mailgun_region == "eu" else "api.mailgun.net"
    return f"https://{host}/v3"


def _mailgun(account, method, path, fields=None):
    data = urllib.parse.urlencode(fields or [], doseq=True).encode() if fields is not None else None
    req = urllib.request.Request(_mailgun_base(account) + path, data=data, method=method)
    req.add_header("Authorization", "Basic " + base64.b64encode(f"api:{account.secret}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        if e.code == 401:
            raise MailError("Mailgun rejected the API key.")
        raise MailError(f"Mailgun error {e.code}: {body}")
    except Exception as e:
        raise MailError(friendly(e))


def send_mailgun(account, *, to, cc, bcc, subject, html, text, in_reply_to="", references="", headers=None, message_id=None, files=None, inline=None):
    if files or inline:  # with attachments or embedded pictures, hand Mailgun the whole message
        m = build_mime(account, to=to, cc=cc, bcc=[], subject=subject, html=html, text=text, in_reply_to=in_reply_to,
                       references=references, headers=headers, message_id=message_id, files=files, inline=inline)
        boundary = "crmninja" + base64.b16encode(os.urandom(8)).decode()
        parts = []
        for x in list(to) + list(cc or []) + list(bcc or []):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="to"\r\n\r\n{x}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="o:tracking"\r\n\r\nno\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="message"; filename="message.mime"\r\nContent-Type: message/rfc822\r\n\r\n'.encode()
                     + m.as_bytes() + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(_mailgun_base(account) + f"/{account.mailgun_domain}/messages.mime", data=body, method="POST")
        req.add_header("Authorization", "Basic " + base64.b64encode(f"api:{account.secret}".encode()).decode())
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                j = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            raise MailError(f"Mailgun error {e.code}: {e.read().decode(errors='replace')[:300]}")
        except Exception as e:
            raise MailError(friendly(e))
        return m["Message-ID"]
    frm = formataddr((account.from_name, account.email)) if account.from_name else account.email
    f = [("from", frm), ("subject", subject or ""), ("text", text or " "), ("html", html or "")]
    f += [("to", x) for x in to] + [("cc", x) for x in cc or []] + [("bcc", x) for x in bcc or []]
    if account.reply_to:
        f.append(("h:Reply-To", account.reply_to))
    if in_reply_to:
        f.append(("h:In-Reply-To", in_reply_to))
    if references:
        f.append(("h:References", references))
    for k, v in (headers or {}).items():
        f.append((f"h:{k}", v))
    f += [("o:tracking", "no")]
    j = _mailgun(account, "POST", f"/{account.mailgun_domain}/messages", f)
    mid = j.get("id") or ""
    return mid if mid.startswith("<") else f"<{mid}>"


def _imap(account):
    im = imaplib.IMAP4_SSL(account.imap_host, account.imap_port, timeout=TIMEOUT, ssl_context=_ctx(account))
    im.login(account.username or account.email, account.secret)
    return im


def _q(folder):
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def test(account):
    """Check the settings work. Returns a short success message or raises MailError."""
    if account.provider == "mailgun":
        _mailgun(account, "GET", f"/domains/{account.mailgun_domain}")
        return "Mailgun domain found and API key accepted."
    try:
        s = _smtp(account)
        s.quit()
    except Exception as e:
        raise MailError("Sending (SMTP): " + friendly(e))
    if account.imap_host:
        try:
            im = _imap(account)
            im.select("INBOX", readonly=True)
            im.logout()
        except Exception as e:
            raise MailError("Receiving (IMAP): " + friendly(e))
    return "Signed in to sending" + (" and receiving." if account.imap_host else ".")


def list_folders(account):
    im = _imap(account)
    typ, data = im.list()
    im.logout()
    out = []
    for raw in data or []:
        line = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        name = line.rsplit(' "/" ', 1)[-1].rsplit(' "." ', 1)[-1].strip().strip('"')
        out.append({"name": name, "flags": line.split(")")[0] + ")"})
    return out


def _part_text(msg):
    html = text = ""
    files = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        disp = (part.get_content_disposition() or "")
        ctype = part.get_content_type()
        if disp == "attachment" or (part.get_filename() and disp != "inline"):
            payload = part.get_payload(decode=True) or b""
            files.append({"name": part.get_filename() or "file", "size": len(payload), "type": ctype})
            continue
        try:
            content = part.get_content()
        except Exception:
            content = (part.get_payload(decode=True) or b"").decode(errors="replace")
        if ctype == "text/html" and not html:
            html = content
        elif ctype == "text/plain" and not text:
            text = content
    return html, text, files


def parse(raw):
    msg = email.message_from_bytes(raw, policy=default_policy)
    html, text, files = _part_text(msg)
    try:
        date = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
    except Exception:
        date = None
    return {
        "message_id": (msg["Message-ID"] or "").strip(),
        "in_reply_to": (msg["In-Reply-To"] or "").strip(),
        "references": " ".join(str(msg["References"] or "").split()),
        "from": str(msg["From"] or ""),
        "to": addr_list([str(msg["To"] or "")]),
        "cc": addr_list([str(msg["Cc"] or "")]),
        "subject": str(msg["Subject"] or ""),
        "html": html, "text": text, "files": files, "date": date,
        "auto": (msg["Auto-Submitted"] or "no").lower() != "no",
    }


def fetch_new(account, folder, state, first_days=30, limit=300):
    """New messages in one folder since the last sync. Returns (list of (uid, parsed, flags), new state)."""
    im = _imap(account)
    try:
        typ, _ = im.select(_q(folder), readonly=True)
        if typ != "OK":
            return [], state
        uv = (im.response("UIDVALIDITY")[1] or [b""])[0]
        uv = uv.decode() if isinstance(uv, bytes) else str(uv or "")
        last = int(state.get("last_uid", 0)) if state.get("uidvalidity") == uv else 0
        if last:
            typ, data = im.uid("SEARCH", None, f"UID {last + 1}:*")
        else:
            since = time.strftime("%d-%b-%Y", time.gmtime(time.time() - first_days * 86400))
            typ, data = im.uid("SEARCH", None, f"SINCE {since}")
        uids = [int(x) for x in (data[0] or b"").split() if int(x) > last][-limit:]
        out = []
        for i in range(0, len(uids), 25):
            chunk = ",".join(str(u) for u in uids[i:i + 25])
            typ, data = im.uid("FETCH", chunk, "(UID FLAGS BODY.PEEK[])")
            for item in data or []:
                if not isinstance(item, tuple):
                    continue
                meta = item[0].decode(errors="replace")
                try:
                    uid = int(meta.split("UID ")[1].split()[0].strip(")"))
                except Exception:
                    continue
                flags = meta.split("FLAGS (")[1].split(")")[0] if "FLAGS (" in meta else ""
                out.append((uid, parse(item[1]), flags))
        new_last = max([last] + uids)
        return out, {"uidvalidity": uv, "last_uid": new_last}
    finally:
        try:
            im.logout()
        except Exception:
            pass
