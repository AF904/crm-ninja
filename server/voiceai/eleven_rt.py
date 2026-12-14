"""ElevenLabs realtime speech-to-text and text-to-speech over WebSockets, used instead of Mistral when
Admin > AI calling > Voice service is ElevenLabs. Same interface as mistral_rt (Transcriber, Speaker), so
the engine doesn't care which one it has.

Speech-to-text: /v1/speech-to-text/realtime (Scribe realtime). We send input_audio_chunk messages
(base64 audio); it sends partial_transcript (the whole utterance so far, which may revise earlier
words) and committed_transcript when its voice activity detection decides the caller finished. These
are turned into the events the engine knows: turn.start, transcription.text.set (replace what was
heard this turn) and turn.end. There is no early "probably done" signal, so replies aren't started
early the way they are with Mistral.

Text-to-speech: /v1/text-to-speech/{voice}/stream-input. The first message is a single space plus
settings; then text pieces; {"flush": true} makes it speak what it has (sentence ends); {"text": ""}
ends it. It sends {"audio": base64} pieces and finally {"isFinal": true}. We ask for 24 kHz 16-bit PCM
and turn it into 24 kHz float32, the format Mistral sends, so the phone and browser code is unchanged."""
import asyncio
import base64
import json
import logging
import os
from urllib.parse import urlencode

import numpy as np
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

log = logging.getLogger("voiceai.elevenlabs")
WSS = "wss://api.elevenlabs.io/v1"
STT_MODEL = os.environ.get("ELEVENLABS_STT_MODEL", "scribe_v2_realtime")
TURN_SILENCE_MS = int(os.environ.get("AI_TURN_SILENCE_MS", "500"))
LANGUAGE = os.environ.get("AI_LANGUAGE", "")
# Text it waits for before speaking, unless flushed sooner (the engine flushes at sentence ends)
CHUNK_SCHEDULE = [50, 90, 120, 160]
# Mistral-style audio settings -> ElevenLabs' audio_format names
STT_FORMATS = {("pcm_mulaw", 8000): "ulaw_8000", ("pcm_s16le", 8000): "pcm_8000", ("pcm_s16le", 16000): "pcm_16000",
               ("pcm_s16le", 22050): "pcm_22050", ("pcm_s16le", 24000): "pcm_24000", ("pcm_s16le", 44100): "pcm_44100",
               ("pcm_s16le", 48000): "pcm_48000"}
STT_ERRORS = {"error", "auth_error", "quota_exceeded", "commit_throttled", "unaccepted_terms", "rate_limited", "queue_overflow",
              "resource_exhausted", "session_time_limit_exceeded", "input_error", "chunk_size_exceeded", "transcriber_error"}


class ElevenError(Exception):
    pass


def _headers(key):
    return {"xi-api-key": key}


def _msg(m):
    e = m.get("error") or m.get("message") or m.get("detail") or m
    if isinstance(e, dict):
        e = e.get("message") or e
    return str(e)[:300]


def s16_to_f32(b):
    """16-bit signed little-endian PCM bytes -> float32 little-endian PCM bytes."""
    return (np.frombuffer(b, dtype="<i2").astype("<f4") / 32768.0).astype("<f4").tobytes()


class Transcriber:
    """One per call. send() the caller's audio; on_event(type, message) gets Mistral-style events."""

    def __init__(self, key, on_event, encoding="pcm_mulaw", rate=8000, model=None, silence_ms=None):
        self.key, self.on_event = key, on_event
        self.silence_ms = silence_ms or TURN_SILENCE_MS
        self.encoding, self.rate = encoding, rate
        self.model = model or STT_MODEL
        self.ws = None
        self.task = None
        self.seconds = 0.0
        self.in_turn = False
        self._bytes_per_sec = rate * (1 if encoding in ("pcm_mulaw", "pcm_alaw") else 2)

    async def start(self):
        fmt = STT_FORMATS.get((self.encoding, self.rate))
        if not fmt:
            raise ElevenError(f"ElevenLabs speech-to-text can't take {self.encoding} at {self.rate} Hz.")
        q = {"model_id": self.model, "audio_format": fmt, "commit_strategy": "vad",
             "vad_silence_threshold_secs": round(self.silence_ms / 1000, 2)}
        if LANGUAGE:
            q["language_code"] = LANGUAGE
        try:
            self.ws = await connect(f"{WSS}/speech-to-text/realtime?" + urlencode(q), additional_headers=_headers(self.key),
                                    open_timeout=10, max_size=None)
        except Exception as e:
            raise ElevenError(f"Couldn't reach ElevenLabs speech-to-text: {e}")
        try:
            m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=10))
        except ConnectionClosed as e:
            raise ElevenError(f"ElevenLabs speech-to-text closed the connection: {e.rcvd.reason if e.rcvd else e}")
        except asyncio.TimeoutError:
            raise ElevenError("ElevenLabs speech-to-text didn't answer.")
        if m.get("message_type") in STT_ERRORS:
            raise ElevenError(f"ElevenLabs speech-to-text: {_msg(m)}")
        if m.get("message_type") != "session_started":
            raise ElevenError(f"ElevenLabs speech-to-text sent {m.get('message_type')!r} instead of session_started")
        self.task = asyncio.create_task(self._read())

    async def _emit(self, t, m):
        try:
            await self.on_event(t, m)
        except Exception:
            log.exception("STT event handler failed on %s", t)

    async def _read(self):
        try:
            async for raw in self.ws:
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                t = m.get("message_type") or ""
                text = (m.get("text") or "").strip()
                if t == "partial_transcript":
                    if not text:
                        continue
                    if not self.in_turn:
                        self.in_turn = True
                        await self._emit("turn.start", {})
                    await self._emit("transcription.text.set", {"text": text})
                elif t == "committed_transcript":
                    if not text and not self.in_turn:
                        continue
                    if not self.in_turn:
                        await self._emit("turn.start", {})
                    if text:
                        await self._emit("transcription.text.set", {"text": text})
                    self.in_turn = False
                    await self._emit("turn.end", {})
                elif t in STT_ERRORS:
                    log.warning("ElevenLabs STT error: %s", _msg(m))
                    await self._emit("error", {"error": _msg(m)})
        except ConnectionClosed as e:
            log.info("ElevenLabs STT closed: %s", e)
        except asyncio.CancelledError:
            pass

    async def send(self, audio):
        if not self.ws:
            return
        self.seconds += len(audio) / self._bytes_per_sec
        try:
            await self.ws.send(json.dumps({"message_type": "input_audio_chunk", "audio_base_64": base64.b64encode(audio).decode(),
                                           "commit": False, "sample_rate": self.rate}))
        except ConnectionClosed:
            pass

    async def close(self):
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
        if self.task:
            self.task.cancel()


class Speaker:
    """One text-to-speech session (one AI reply), used like mistral_rt.Speaker: open() ahead of time,
    add() text, flush() at sentence ends, end(), and iterate audio() (float32 PCM at 24 kHz)."""

    def __init__(self, key, voice_id, model):
        self.key, self.voice_id, self.model = key, voice_id, model
        self.ws = None
        self.chars = 0
        self.closed = False
        self.unflushed = False
        self.flushes = 0
        self.ended = False
        self._odd = b""

    async def open(self):
        q = {"model_id": self.model, "output_format": "pcm_24000", "inactivity_timeout": 180}
        url = f"{WSS}/text-to-speech/{self.voice_id}/stream-input?" + urlencode(q)
        try:
            self.ws = await connect(url, additional_headers=_headers(self.key), open_timeout=10, max_size=None)
            await self.ws.send(json.dumps({"text": " ", "voice_settings": {"stability": 0.5, "similarity_boost": 0.8},
                                           "generation_config": {"chunk_length_schedule": CHUNK_SCHEDULE}}))
        except Exception as e:
            raise ElevenError(f"Couldn't reach ElevenLabs text-to-speech: {e}")
        return self

    async def add(self, text):
        if text and not self.closed:
            self.chars += len(text)
            self.unflushed = True
            await self.ws.send(json.dumps({"text": text}))

    async def flush(self):
        if not self.closed and self.unflushed:
            self.unflushed = False
            self.flushes += 1
            await self.ws.send(json.dumps({"text": " ", "flush": True}))

    async def end(self):
        if not self.closed and not self.ended:
            await self.flush()
            self.ended = True
            await self.ws.send(json.dumps({"text": ""}))

    def _pcm(self, b):
        b = self._odd + b
        cut = len(b) - len(b) % 2
        self._odd = b[cut:]
        return s16_to_f32(b[:cut]) if cut else b""

    async def audio(self):
        """Yields PCM bytes (float32, 24 kHz) until the reply's audio is done."""
        try:
            while True:
                m = json.loads(await self.ws.recv())
                if m.get("audio"):
                    pcm = self._pcm(base64.b64decode(m["audio"]))
                    if pcm:
                        yield pcm
                if m.get("isFinal"):
                    return
                if not m.get("audio") and (m.get("error") or m.get("message")):
                    raise ElevenError(f"ElevenLabs text-to-speech: {_msg(m)}")
        except ConnectionClosed as e:
            if self.ended and (not e.rcvd or e.rcvd.code == 1000):
                return  # closed once the last audio was out
            raise ElevenError(f"ElevenLabs text-to-speech stopped: {(e.rcvd.reason or e.rcvd.code) if e.rcvd else 'connection lost'}")

    async def close(self):
        self.closed = True
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
