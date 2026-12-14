"""The voiceai service: uvicorn voiceai.asgi:app --port 8001

  GET  /voice-ai/health     is it up
  WS   /voice-ai/stream     Twilio Media Streams (bidirectional). The call's <Stream> carries a signed,
                            single-use token as a custom parameter; anything else is refused.
  WS   /voice-ai/practice   the browser practice page (signed-in users with dialer or admin access;
                            same-site Origin only). Mic audio in (16 kHz 16-bit PCM), AI audio out
                            (24 kHz float32 PCM), plus JSON events for the live transcript.

Why Starlette + uvicorn rather than Django Channels: we only need two WebSocket endpoints and no
fan-out between processes (the CRM screens read the live transcript from the database), so a
small ASGI app is enough and needs no channel layer or Redis."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "crmninja.settings")
django.setup()

import asyncio  # noqa: E402
import base64  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
from urllib.parse import urlparse  # noqa: E402

from django.conf import settings  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402
from starlette.routing import Route, WebSocketRoute  # noqa: E402
from starlette.websockets import WebSocket, WebSocketDisconnect  # noqa: E402

from . import store  # noqa: E402
from .audio import PhoneEncoder  # noqa: E402
from .engine import SPEECH_ERRORS, Conversation  # noqa: E402
from .store import db  # noqa: E402

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("voiceai")


def missing_keys(cfg):
    speech = "ElevenLabs" if cfg.get("speech") == "elevenlabs" else "Mistral"
    out = [n for k, n in (("speech_key", speech), ("anthropic_key", "Anthropic")) if not cfg.get(k)]
    return f"Add the {' and '.join(out)} API key{'s' if len(out) > 1 else ''} in Admin > AI calling." if out else ""


class Sender:
    """Serializes sends on one WebSocket and ignores sends after it closed."""

    def __init__(self, ws):
        self.ws = ws
        self.lock = asyncio.Lock()
        self.closed = False

    async def text(self, data):
        if self.closed:
            return
        async with self.lock:
            try:
                await self.ws.send_text(data if isinstance(data, str) else json.dumps(data))
            except Exception:
                self.closed = True

    async def bytes(self, data):
        if self.closed:
            return
        async with self.lock:
            try:
                await self.ws.send_bytes(data)
            except Exception:
                self.closed = True

    async def close(self, code=1000):
        if not self.closed:
            self.closed = True
            try:
                await self.ws.close(code)
            except Exception:
                pass


# ---------------- Twilio ----------------
class TwilioTransport:
    def __init__(self, ws):
        self.out = Sender(ws)
        self.ws = ws
        self.stream = ""
        self.enc = PhoneEncoder()
        self.id = None
        self.conv = None

    async def send_audio(self, pcm):
        frames = self.enc.feed(pcm)
        if frames:
            await self._media(b"".join(frames))

    async def _media(self, mulaw):
        await self.out.text({"event": "media", "streamSid": self.stream, "media": {"payload": base64.b64encode(mulaw).decode()}})

    async def end_of_reply(self, mark):
        rest = self.enc.flush()
        if rest:
            await self._media(b"".join(rest))
        await self.out.text({"event": "mark", "streamSid": self.stream, "mark": {"name": mark}})

    async def clear(self):
        self.enc.reset()
        await self.out.text({"event": "clear", "streamSid": self.stream})

    async def event(self, data):
        pass  # the CRM screens read the transcript from the database

    async def hangup(self):
        await db(store.hangup)(self.id)

    async def transfer(self, reason):
        return await db(store.transfer)(self.id, reason)

    async def run(self):
        error = ""
        try:
            while True:
                m = json.loads(await self.ws.receive_text())
                ev = m.get("event")
                if ev == "start":
                    st = m.get("start") or {}
                    self.stream = st.get("streamSid") or m.get("streamSid") or ""
                    self.id = store.check_token((st.get("customParameters") or {}).get("token"))
                    cfg = await db(store.setup)(self.id) if self.id else None
                    if not cfg:
                        log.warning("refused a media stream with a bad or used token")
                        await self.out.close(1008)
                        return
                    if (msg := missing_keys(cfg)):
                        await db(store.finish)(self.id, error=msg, failed=True)
                        await self.hangup()
                        return
                    self.conv = Conversation(cfg, self, "pcm_mulaw", 8000)
                    try:
                        await self.conv.start()
                    except SPEECH_ERRORS as e:
                        error = str(e)
                        await self.hangup()
                        return
                elif ev == "media" and self.conv:
                    await self.conv.audio_in(base64.b64decode((m.get("media") or {}).get("payload") or ""))
                elif ev == "mark" and self.conv:
                    self.conv.played((m.get("mark") or {}).get("name"))
                elif ev == "stop":
                    return
        except WebSocketDisconnect:
            pass
        except Exception as e:
            log.exception("media stream failed")
            error = f"{type(e).__name__}: {e}"
        finally:
            if self.conv:
                await self.conv.close(error)
            elif self.id and error:
                await db(store.finish)(self.id, error=error, failed=True)


async def twilio_stream(ws: WebSocket):
    await ws.accept()
    await TwilioTransport(ws).run()


# ---------------- browser practice ----------------
class PracticeTransport:
    def __init__(self, out):
        self.out = out
        self.conv = None
        self.rest = b""

    async def send_audio(self, pcm):
        # whole float32 samples only: a chunk that splits a sample would garble everything after it
        data = self.rest + pcm
        cut = len(data) - len(data) % 4
        self.rest = data[cut:]
        if cut:
            await self.out.bytes(data[:cut])

    async def end_of_reply(self, mark):
        await self.out.text({"type": "mark", "mark": mark})

    async def clear(self):
        self.rest = b""
        await self.out.text({"type": "clear"})

    async def event(self, data):
        await self.out.text(data)

    async def hangup(self):
        await self.out.text({"type": "ended", "outcome": (self.conv.result.get("outcome") if self.conv else "") or ""})
        await self.out.close()

    async def transfer(self, reason):
        await self.out.text({"type": "transfer", "reason": reason})
        if self.conv:
            asyncio.get_running_loop().call_later(2.5, lambda: asyncio.ensure_future(self.hangup()))
        return True, "Transferred (practice: no real person is connected)."


def origin_ok(ws):
    o = ws.headers.get("origin") or ""
    allowed = {urlparse(x)._replace(path="").geturl().rstrip("/") for x in [settings.PUBLIC_URL, *settings.CSRF_TRUSTED_ORIGINS]}
    return o.rstrip("/") in allowed


async def practice(ws: WebSocket):
    if not origin_ok(ws):
        await ws.close(1008)
        return
    user = await db(store.user_from_session)(ws.cookies.get(settings.SESSION_COOKIE_NAME))
    if not user:
        await ws.close(1008)
        return
    await ws.accept()
    out = Sender(ws)
    q = ws.query_params
    cid = int(q["campaign"]) if (q.get("campaign") or "").isdigit() else None
    aid = await db(store.new_practice)(user, cid, (q.get("voice") or "")[:120], (q.get("voiceName") or "")[:120], q.get("setup") == "1")
    cfg = await db(store.setup)(aid) if aid else None
    if not cfg:
        await out.text({"type": "error", "message": "Pick a campaign first."})
        await out.close()
        return
    if (msg := missing_keys(cfg)):
        await out.text({"type": "error", "message": msg})
        await db(store.finish)(aid, error=msg, failed=True)
        await out.close()
        return
    tx = PracticeTransport(out)
    conv = tx.conv = Conversation(cfg, tx, "pcm_s16le", 16000)
    error = ""
    try:
        await out.text({"type": "ready", "id": aid})
        await conv.start()
        while True:
            m = await ws.receive()
            if m.get("type") == "websocket.disconnect":
                break
            if m.get("bytes"):
                await conv.audio_in(m["bytes"])
            elif m.get("text"):
                try:
                    j = json.loads(m["text"])
                except ValueError:
                    continue
                if j.get("type") == "text":
                    await conv.text_in(str(j.get("text") or ""))
                elif j.get("type") == "played":
                    conv.played(str(j.get("mark") or ""))
                elif j.get("type") == "hangup":
                    break
    except WebSocketDisconnect:
        pass
    except SPEECH_ERRORS as e:
        error = str(e)
        await out.text({"type": "error", "message": error})
    except Exception as e:
        log.exception("practice session failed")
        error = f"{type(e).__name__}: {e}"
    finally:
        await conv.close(error)
        await out.close()


async def health(request):
    return JSONResponse({"ok": True})


app = Starlette(routes=[
    Route("/voice-ai/health", health),
    WebSocketRoute("/voice-ai/stream", twilio_stream),
    WebSocketRoute("/voice-ai/practice", practice),
])
