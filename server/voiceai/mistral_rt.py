"""Mistral realtime speech-to-text and text-to-speech over WebSockets.

Message shapes come from Mistral's SDK (mistralai 3.x, extra/realtime) and were checked against the
live API: transcription at /v1/audio/transcriptions/realtime takes base64 audio in
input_audio.append messages and sends transcription.text.delta plus turn.start / turn.eager_end /
turn.resume / turn.end (its own end-of-turn detection). Speech at /v1/audio/speech/realtime takes
input_text.append / input_text.flush / input_text.end and sends speech.audio.delta (base64 PCM,
float32 at 24 kHz) then speech.audio.done."""
import asyncio
import base64
import json
import logging
import os
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

log = logging.getLogger("voiceai.mistral")
WSS = "wss://api.mistral.ai/v1"
STT_MODEL = os.environ.get("MISTRAL_STT_MODEL", "voxtral-mini-transcribe-realtime-3-0")
TURN_SILENCE_MS = int(os.environ.get("AI_TURN_SILENCE_MS", "500"))
LANGUAGE = os.environ.get("AI_LANGUAGE", "")


class MistralError(Exception):
    pass


def _headers(key):
    return {"Authorization": f"Bearer {key}"}


async def _handshake(ws, what):
    try:
        raw = await asyncio.wait_for(ws.recv(), timeout=10)
    except ConnectionClosed as e:
        raise MistralError(f"Mistral {what} closed the connection: {e.rcvd.reason if e.rcvd else e}")
    m = json.loads(raw)
    if m.get("type") == "error":
        raise MistralError(f"Mistral {what}: {_msg(m)}")
    if m.get("type") != "session.created":
        raise MistralError(f"Mistral {what} sent {m.get('type')!r} instead of session.created")
    return m.get("session") or {}


def _msg(m):
    e = m.get("error")
    if isinstance(e, dict):
        msg = e.get("message")
        if isinstance(msg, dict):
            msg = msg.get("detail")
        return str(msg or e)
    return str(e or m)[:300]


class Transcriber:
    """One per call. send() the caller's audio; on_event(type, message) gets every server event."""

    def __init__(self, key, on_event, encoding="pcm_mulaw", rate=8000, model=None, silence_ms=None):
        self.key, self.on_event = key, on_event
        self.silence_ms = silence_ms or TURN_SILENCE_MS
        self.encoding, self.rate = encoding, rate
        self.model = model or STT_MODEL
        self.ws = None
        self.task = None
        self.seconds = 0.0
        self._bytes_per_sec = rate * (1 if encoding in ("pcm_mulaw", "pcm_alaw") else 2)

    async def start(self):
        url = f"{WSS}/audio/transcriptions/realtime?" + urlencode({"model": self.model})
        try:
            self.ws = await connect(url, additional_headers=_headers(self.key), open_timeout=10, max_size=None)
        except Exception as e:
            raise MistralError(f"Couldn't reach Mistral speech-to-text: {e}")
        await _handshake(self.ws, "speech-to-text")
        session = {"audio_format": {"encoding": self.encoding, "sample_rate": self.rate},
                   "turn_detection": {"min_silence_ms": self.silence_ms}}
        if LANGUAGE:
            session["language"] = LANGUAGE
        await self.ws.send(json.dumps({"type": "session.update", "session": session}))
        self.task = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                t = m.get("type") or ""
                if t == "error":
                    log.warning("Mistral STT error: %s", _msg(m))
                try:
                    await self.on_event(t, m)
                except Exception:
                    log.exception("STT event handler failed on %s", t)
        except ConnectionClosed as e:
            log.info("Mistral STT closed: %s", e)
        except asyncio.CancelledError:
            pass

    async def send(self, audio):
        if not self.ws:
            return
        self.seconds += len(audio) / self._bytes_per_sec
        try:
            await self.ws.send(json.dumps({"type": "input_audio.append", "audio": base64.b64encode(audio).decode()}))
        except ConnectionClosed:
            pass

    async def close(self):
        if self.ws:
            try:
                await self.ws.send(json.dumps({"type": "input_audio.end"}))
            except Exception:
                pass
            try:
                await self.ws.close()
            except Exception:
                pass
        if self.task:
            self.task.cancel()


class Speaker:
    """One text-to-speech session (one AI reply). Open it ahead of time; then add() text as Claude
    writes it, flush() at sentence ends, end() when the reply is complete, and iterate audio().

    Mistral sends speech.audio.done once per flush (checked live), and drops the connection
    without a close frame after the last one, so audio() counts flushes to know when it's over."""

    def __init__(self, key, voice_id, model):
        self.key, self.voice_id, self.model = key, voice_id, model
        self.ws = None
        self.chars = 0
        self.closed = False
        self.unflushed = False
        self.flushes = 0
        self.dones = 0
        self.ended = False

    async def open(self):
        url = f"{WSS}/audio/speech/realtime?" + urlencode({"model": self.model})
        try:
            self.ws = await connect(url, additional_headers=_headers(self.key), open_timeout=10, max_size=None)
        except Exception as e:
            raise MistralError(f"Couldn't reach Mistral text-to-speech: {e}")
        await _handshake(self.ws, "text-to-speech")
        await self.ws.send(json.dumps({"type": "session.update", "session": {
            "voice": self.voice_id, "response_format": "pcm", "streaming_mode": "responsive"}}))
        return self

    async def add(self, text):
        if text and not self.closed:
            self.chars += len(text)
            self.unflushed = True
            await self.ws.send(json.dumps({"type": "input_text.append", "text": text}))

    async def flush(self):
        if not self.closed and self.unflushed:
            self.unflushed = False
            self.flushes += 1
            await self.ws.send(json.dumps({"type": "input_text.flush"}))

    async def end(self):
        if not self.closed and not self.ended:
            await self.flush()
            self.ended = True
            await self.ws.send(json.dumps({"type": "input_text.end"}))

    def _finished(self):
        return self.ended and self.dones >= self.flushes

    async def audio(self):
        """Yields PCM bytes (float32, 24 kHz) until the reply's audio is done."""
        try:
            while not self._finished():
                m = json.loads(await self.ws.recv())
                t = m.get("type")
                if t == "speech.audio.delta":
                    yield base64.b64decode(m.get("audio_data") or "")
                elif t == "speech.audio.done":
                    self.dones += 1
                elif t == "error":
                    raise MistralError(f"Mistral text-to-speech: {_msg(m)}")
        except ConnectionClosed as e:
            if self._finished() or (self.ended and not e.rcvd):
                return  # Mistral hangs up once the last audio is out
            raise MistralError(f"Mistral text-to-speech stopped: {(e.rcvd.reason or e.rcvd.code) if e.rcvd else 'connection lost'}")

    async def close(self):
        self.closed = True
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
