"""One live AI conversation, the same for a phone call (Twilio) and the browser practice page.

  caller audio -> Mistral (or ElevenLabs) realtime transcription (it also decides when the caller finished a turn)
  finished turn -> Claude, streaming -> each piece of text goes straight into Mistral (or ElevenLabs) realtime speech
  speech audio -> the transport (Twilio frames, or the browser)

Latency: the speech session for the next reply is opened ahead of time, Claude's text is spoken as it
arrives (flushed at each sentence end), and when transcription says the caller is probably done
(turn.eager_end) the reply starts early; its audio is held until the turn really ends, and thrown
away if the caller keeps talking (turn.resume) or said something different.

Barge-in: if the caller starts talking while the AI is speaking, the transport is told to clear its
audio, the reply in progress is cancelled, and the part already said is kept in the history, marked
as cut off.

A transport provides: send_audio(pcm), end_of_reply(mark), clear(), event(dict), hangup(),
transfer(reason) -> (ok, message). It calls played(mark) when a reply finished playing."""
import asyncio
import logging
import os
import re
import time

from websockets.protocol import State

from . import brain as B
from . import store
from . import eleven_rt
from .eleven_rt import ElevenError
from .mistral_rt import MistralError, Speaker, Transcriber
from .store import db

log = logging.getLogger("voiceai.engine")
SPEECH_ERRORS = (MistralError, ElevenError)


def speech_classes(cfg):
    """(Transcriber, Speaker) for the voice service in cfg["speech"]: Mistral unless it says elevenlabs."""
    if cfg.get("speech") == "elevenlabs":
        return eleven_rt.Transcriber, eleven_rt.Speaker
    return Transcriber, Speaker
SENTENCE_END = re.compile(r"[.!?…][\"')\]]?(\s|$)")
TURN_GRACE = float(os.environ.get("AI_TURN_GRACE_SECS", "0.12"))  # wait for the last words' text after turn.end
SPECULATE = os.environ.get("AI_SPECULATE", "1") not in ("0", "false", "no")
SILENCE_SECS = 12
SPEAKER_MAX_IDLE = 45  # a pre-opened speech session older than this is replaced


def _norm(t):
    return re.sub(r"[^a-z0-9 ]", "", (t or "").lower()).split()


# Sounds people make while listening. Said over the AI, they don't interrupt it.
BACKCHANNEL = {"mm", "mmm", "mhm", "mmhmm", "hm", "hmm", "uh", "um", "huh", "uhhuh", "ah", "oh", "ok", "okay", "yeah", "yep", "right",
               "sure", "alright", "aha", "i", "see"}
# Short words that do mean "stop talking".
STOP_WORDS = {"stop", "wait", "hold", "sorry", "excuse", "hello", "hey", "no", "nope", "pardon", "what"}


def is_echo(words, ai_words):
    """The AI's own voice coming back through the caller's speaker or phone."""
    return bool(words) and sum(w in ai_words for w in words) >= max(1, 0.7 * len(words))


def is_backchannel(words):
    return bool(words) and all(w in BACKCHANNEL for w in words)


class Reply:
    def __init__(self, text, speculative, t_end):
        self.user_text = text
        self.speculative = speculative
        self.released = asyncio.Event()
        if not speculative:
            self.released.set()
        self.t_end = t_end
        self.msgs = None
        self.said = ""
        self.task = None
        self.speaker = None
        self.cancelled = False
        self.final_added = False
        self.tool_ids = []  # tool_use ids still waiting for a tool_result
        self.audio_bytes = 0
        self.timing = {}

    def release(self, t_end):
        self.speculative = False
        self.t_end = t_end
        self.released.set()


class Conversation:
    def __init__(self, cfg, transport, stt_encoding="pcm_mulaw", stt_rate=8000):
        self.cfg = cfg
        self.id = cfg["id"]
        self.tx = transport
        self.brain = B.Brain(cfg["anthropic_key"], cfg["system"], cfg["tools"])
        self.speech_key = cfg.get("speech_key") or cfg.get("mistral_key")
        stt_cls, self.speaker_cls = speech_classes(cfg)
        self.stt = stt_cls(self.speech_key, self.on_stt, stt_encoding, stt_rate, silence_ms=cfg.get("silence_ms"))
        self.interrupt = cfg.get("interruptions") or "normal"
        self.t0 = time.monotonic()
        self.last_activity = self.t0
        self.heard = ""
        self.heard_base = ""  # heard before this turn, for services that resend the whole turn (transcription.text.set)
        self.current = None  # the reply being generated or played
        self.spec = None     # a reply started early (speculative)
        self.pending_marks = set()
        self.mark_n = 0
        self.drained = asyncio.Event()
        self.drained.set()
        self.user_talking = False
        self.nudged = False
        self.ending = False
        self.done = False
        self.lines = []
        self.ai_recent = ""  # what the AI said lately, to recognise its own echo
        self.result = {}
        self.tts_chars = 0
        self.tasks = set()
        self._next = None
        self._next_at = 0
        self.held = False    # a manager barged in: the AI stays quiet and keeps listening
        self.held_heard = []

    def now(self):
        return time.monotonic() - self.t0

    def _spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    # ---------------- start / stop ----------------
    async def start(self):
        self._prewarm()
        await self.stt.start()
        await self.tx.event({"type": "state", "state": "speaking"})
        self.current = Reply("", False, self.now())
        self.current.task = self._spawn(self._run(self.current, fixed=self.cfg["opening"]))
        self._spawn(self._watch())

    async def close(self, error=""):
        if self.done:
            return
        self.done = True
        for r in (self.current, self.spec):
            if r:
                r.cancelled = True
                if r.task and r.task is not asyncio.current_task():
                    r.task.cancel()
                await self._close_speaker(r)
        for t in list(self.tasks):
            if t is not asyncio.current_task():
                t.cancel()
        await self.stt.close()
        if self._next:
            self._next.cancel()
            try:
                sp = await self._next
                await sp.close()
            except BaseException:
                pass
        usage = {**self.brain.usage, "tts_chars": self.tts_chars, "stt_secs": round(self.stt.seconds, 1)}
        summary = self.result.get("summary") or ""
        if not summary and any(x["who"] == "caller" for x in self.lines):
            summary = await self.brain.summarize(B.transcript_text(self.lines))
        await db(store.finish)(self.id, self.result.get("outcome", ""), summary, self.result.get("callback"), usage, error, bool(error))

    # ---------------- speech sessions ----------------
    def _prewarm(self):
        self._next = asyncio.create_task(self.speaker_cls(self.speech_key, self.cfg["voice_id"], self.cfg["tts_model"]).open())
        self._next_at = time.monotonic()

    async def _speaker(self):
        t, age = self._next, time.monotonic() - self._next_at
        self._prewarm()
        try:
            sp = await t
            if age < SPEAKER_MAX_IDLE and sp.ws.state == State.OPEN:
                return sp
            await sp.close()
        except SPEECH_ERRORS as e:
            log.warning("pre-opened speech session failed: %s", e)
        return await self.speaker_cls(self.speech_key, self.cfg["voice_id"], self.cfg["tts_model"]).open()

    async def _close_speaker(self, r):
        if r and r.speaker:
            self.tts_chars += r.speaker.chars
            sp, r.speaker = r.speaker, None
            await sp.close()

    # ---------------- caller side ----------------
    async def audio_in(self, chunk):
        if not self.done:
            await self.stt.send(chunk)

    async def text_in(self, text):
        """Typed instead of spoken (practice page)."""
        text = (text or "").strip()[:1000]
        if not text or self.done or self.ending:
            return
        if self.busy():
            await self.barge_in()
        self.last_activity = time.monotonic()
        await self._caller_said(text, self.now())

    def busy(self):
        return bool(self.current) or bool(self.pending_marks)

    async def on_stt(self, t, m):
        if self.done:
            return
        if t in ("transcription.text.delta", "transcription.text.set"):
            if t == "transcription.text.set":  # ElevenLabs: the whole turn so far, possibly with earlier words corrected
                self.heard = self.heard_base + (m.get("text") or "")
            else:
                self.heard += m.get("text") or ""
            self.last_activity = time.monotonic()
            await self.tx.event({"type": "partial", "text": self.heard.strip()})
            # Interrupt the AI only for real words: not noise, not "mm-hmm", not its own voice echoing back.
            if self.busy() and not self.ending and self.wants_floor(self.heard):
                await self.barge_in()
                await self.tx.event({"type": "state", "state": "listening"})
        elif t == "turn.start":
            self.user_talking, self.nudged = True, False
            self.heard_base = self.heard.strip() + " " if self.heard.strip() else ""
            self.last_activity = time.monotonic()
            if not self.busy():
                await self.tx.event({"type": "state", "state": "listening"})
        elif t == "turn.eager_end":
            if SPECULATE and not self.current and not self.spec and not self.ending and self.heard.strip():
                self.spec = self._start(self.heard.strip(), speculative=True)
        elif t == "turn.resume":
            if self.spec:
                await self._cancel(self.spec)
                self.spec = None
        elif t == "turn.end":
            self.user_talking = False
            self.last_activity = time.monotonic()
            self._spawn(self._turn_ended(self.now()))
        elif t == "error":
            await db(store.set_error)(self.id, f"Speech-to-text: {m.get('error')}")

    def _ai_words(self):
        said = self.current.said if self.current else ""
        return set(_norm(self.ai_recent + " " + said))

    def wants_floor(self, heard):
        words = _norm(heard)
        if not words or is_echo(words, self._ai_words()):
            return False
        if self.interrupt == "easy":  # any real word stops it, even "okay"
            return True
        if is_backchannel(words):
            return False
        if self.interrupt == "hard":  # only a clear attempt to take over
            return len(words) >= 4 or words[0] in STOP_WORDS
        return len(words) >= 2 or words[0] in STOP_WORDS

    async def _turn_ended(self, t_end):
        await asyncio.sleep(TURN_GRACE)
        text, self.heard, self.heard_base = self.heard.strip(), "", ""
        if text and self.busy() and not self.wants_floor(text) and (is_echo(_norm(text), self._ai_words()) or is_backchannel(_norm(text))):
            text = ""  # an echo or an "uh-huh" while the AI talks: not a turn
        if not text or self.ending:
            if self.spec:
                await self._cancel(self.spec)
                self.spec = None
            return
        await self._caller_said(text, t_end)

    async def _caller_said(self, text, t_end):
        self._line("caller", text, t_end)
        if self.held:
            self.held_heard.append(text)
            if self.spec:
                await self._cancel(self.spec)
                self.spec = None
            return
        spec, self.spec = self.spec, None
        if spec and not spec.cancelled and _norm(spec.user_text) == _norm(text) and not self.current:
            self.brain.commit(spec.msgs)
            self.current = spec
            spec.release(t_end)
            return
        if spec:
            await self._cancel(spec)
        if self.current or self.pending_marks:
            await self.barge_in()
        self._start(text, speculative=False, t_end=t_end)

    # ---------------- AI side ----------------
    def _start(self, text, speculative, t_end=None, msgs=None):
        r = Reply(text, speculative, self.now() if t_end is None else t_end)
        r.msgs = msgs if msgs is not None else self.brain.with_user(text)
        if not speculative:
            self.brain.commit(r.msgs)
            self.current = r
        r.task = self._spawn(self._run(r))
        return r

    async def _run(self, r, fixed=None):
        try:
            r.speaker = await self._speaker()
            pump = asyncio.create_task(self._pump(r))
            final = None
            try:
                if fixed is not None:
                    r.said = fixed
                    await r.speaker.add(fixed)
                    await r.speaker.flush()
                    await r.speaker.end()
                else:
                    final = await self._think(r)
                await pump
            finally:
                if not pump.done():
                    pump.cancel()
            if r.cancelled:
                return
            if r.said.strip():
                self._line("ai", r.said.strip(), self.now())
            await self._mark()
            if r.timing:
                r.timing["chars"] = len(r.said)
                await db(store.add_timing)(self.id, r.timing)
                await self.tx.event({"type": "timing", **r.timing})
            if final is not None:
                await self._after(r, final)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("AI reply failed (call %s)", self.id)
            if not r.cancelled and not self.ending:
                await db(store.set_error)(self.id, f"{type(e).__name__}: {e}")
                self._spawn(self.final_words("Sorry, I'm having a technical problem. Someone will get back to you. Goodbye.", outcome=self._retry_outcome()))
        finally:
            await self._close_speaker(r)
            if self.current is r:
                self.current = None
                if not self.pending_marks:
                    self.drained.set()

    async def _think(self, r):
        async def on_text(delta):
            if r.cancelled:
                return
            if not r.said:
                r.timing.setdefault("_llm", self.now())
            r.said += delta
            await r.speaker.add(delta)
            # flush at sentence ends; the first time also at a comma, so the caller hears something sooner
            if SENTENCE_END.search(delta) or (r.speaker.flushes == 0 and "," in delta and len(r.said) >= 25):
                await r.speaker.flush()

        final = await self.brain.reply(r.msgs, on_text)
        if not r.said.strip():
            # Claude only called a tool, or declined: say something sensible instead of silence.
            names = [b.name for b in final.content if b.type == "tool_use"]
            filler = ("One moment, I'll connect you." if "transfer_to_human" in names else
                      "One moment, let me check the calendar." if "find_meeting_times" in names else
                      "One moment while I book that." if "book_meeting" in names else
                      "Got it, I've written that down." if names == ["save_settings"] else
                      "Thanks for your time. Goodbye." if names else "Sorry, could you say that again?")
            r.said = filler
            await r.speaker.add(filler)
        await r.speaker.flush()
        await r.speaker.end()
        return final

    async def _pump(self, r):
        first = True
        async for pcm in r.speaker.audio():
            if r.cancelled:
                return
            if not r.released.is_set():
                await r.released.wait()
            if r.cancelled:
                return
            if first:
                first = False
                self.drained.clear()
                await self.tx.event({"type": "state", "state": "speaking"})
                if r.user_text:
                    llm = r.timing.pop("_llm", None)
                    r.timing.update({"turn": sum(1 for x in self.lines if x["who"] == "caller"), "llm_ms": max(0, round(((llm or self.now()) - r.t_end) * 1000)),
                                     "audio_ms": max(0, round((self.now() - r.t_end) * 1000)), "early": llm is not None and llm < r.t_end})
            r.audio_bytes += len(pcm)
            await self.tx.send_audio(pcm)

    async def _mark(self):
        self.mark_n += 1
        name = f"r{self.mark_n}"
        self.pending_marks.add(name)
        self.drained.clear()
        await self.tx.end_of_reply(name)

    def played(self, name):
        self.pending_marks.discard(name)
        if not self.pending_marks:
            self.drained.set()
            self.last_activity = time.monotonic()
            self._spawn(self.tx.event({"type": "state", "state": "listening"}))

    async def _after(self, r, final):
        """Claude's reply has been spoken. Run its tools (end, Do Not Call, transfer) once the caller heard it."""
        self.brain.add_assistant(final.content)
        r.final_added = True
        all_ids = [b.id for b in final.content if b.type == "tool_use"]
        if not all_ids:
            return
        r.tool_ids = list(all_ids)
        calls = B.tool_calls(final)
        try:
            await asyncio.wait_for(self.drained.wait(), timeout=r.audio_bytes / 4 / 24000 + 4)
        except asyncio.TimeoutError:
            pass
        if r.cancelled:
            return
        results, looked = [], False
        for tid, name, inp in calls:
            if name == "end_call":
                self.result = {"outcome": inp.get("outcome", ""), "summary": inp.get("summary", ""),
                               "callback": inp.get("callback_in_minutes") if isinstance(inp.get("callback_in_minutes"), int) else None}
                self._spawn(self.end())
                results.append({"type": "tool_result", "tool_use_id": tid, "content": "Call ended."})
            elif name == "do_not_call":
                await db(store.add_dnc)(self.id, str(inp.get("reason", ""))[:100])
                self.result = {"outcome": self._dnc_outcome(), "summary": f"Asked not to be called again: {inp.get('reason', '')}".strip()}
                self._spawn(self.end())
                results.append({"type": "tool_result", "tool_use_id": tid, "content": "Added to Do Not Call. Call ended."})
            elif name == "save_settings":
                ok, msg = await db(store.propose)(self.id, inp, self.cfg.get("voice_ids"))
                results.append({"type": "tool_result", "tool_use_id": tid, "content": msg, **({} if ok else {"is_error": True})})
                proposed = await db(store.proposed)(self.id)
                await self.tx.event({"type": "proposed", "proposed": proposed})
            elif name == "finish_setup":
                self.result = {"summary": str(inp.get("summary", ""))[:1000]}
                self._spawn(self.end())
                results.append({"type": "tool_result", "tool_use_id": tid, "content": "Call ended."})
            elif name in ("find_meeting_times", "book_meeting"):
                fn = store.find_times if name == "find_meeting_times" else store.book_meeting
                ok, msg = await db(fn)(self.id, inp)
                if name == "book_meeting":
                    self._line("note", ("Meeting booked. " if ok else "Booking didn't go through: ") + msg, self.now())
                results.append({"type": "tool_result", "tool_use_id": tid, "content": msg, **({} if ok else {"is_error": True})})
                looked = True
            elif name == "transfer_to_human":
                ok, msg = await self.tx.transfer(str(inp.get("reason", ""))[:200])
                self._line("note", "Transferring to a person" if ok else f"Transfer failed: {msg}", self.now())
                results.append({"type": "tool_result", "tool_use_id": tid, "content": msg, **({} if ok else {"is_error": True})})
                if ok:
                    self.ending = True
                    self.result.setdefault("summary", f"Transferred to a person: {inp.get('reason', '')}")
        answered = {x["tool_use_id"] for x in results}
        results += [{"type": "tool_result", "tool_use_id": i, "content": "Not run: the input was incomplete.", "is_error": True}
                    for i in all_ids if i not in answered]
        self.brain.add_tool_results(results)
        r.tool_ids = []
        if not self.ending and not self.done and (looked or any(x.get("is_error") for x in results)):
            # calendar answers, or a transfer that didn't happen: let Claude tell the caller and carry on
            self.current = None
            self._start("", speculative=False, msgs=list(self.brain.messages))

    def _dnc_outcome(self):
        for k, _ in self.cfg["outcomes"]:
            if k == "dnc":
                return k
        return "dnc"

    def _retry_outcome(self):
        keys = [k for k, _ in self.cfg["outcomes"]]
        return "callback" if "callback" in keys else ""

    # ---------------- a manager barges in ----------------
    async def hold(self, who=""):
        """A manager is talking to the caller now. The AI stops talking and doesn't answer until release()."""
        if self.held or self.done:
            return
        self.held, self.held_heard = True, []
        if self.current or self.pending_marks:
            await self.barge_in()
        if self.spec:
            await self._cancel(self.spec)
            self.spec = None
        self._line("note", f"{who or 'A manager'} joined the call.", self.now())

    async def release(self, who="", say_next=True):
        """Back to the AI. It learns what the caller said meanwhile and carries on."""
        if not self.held or self.done:
            return
        self.held = False
        heard = " / ".join(self.held_heard)[-1500:]
        self._line("note", f"{who or 'The manager'} handed the call back to the AI.", self.now())
        self.brain.note(f"{who or 'A manager from our team'} just joined the call and talked with the caller themselves. "
                        + (f"The caller said meanwhile: {heard}. " if heard else "")
                        + "The manager has left the call now. Carry on naturally from where things stand; don't repeat yourself.")
        self.last_activity = time.monotonic()
        self.nudged = False
        if say_next and not self.ending:
            self._start("(The manager has handed the call back to you. Continue.)", speculative=False)

    def coach(self, text):
        """A manager typed advice for the AI. It sees it with the caller's next words."""
        text = (text or "").strip()[:800]
        if text and not self.done:
            self.brain.note(f"Advice from your manager, who is listening (the caller can't hear this): {text}")
            self._line("note", f"Coach: {text}", self.now())

    # ---------------- interruptions and endings ----------------
    async def barge_in(self):
        r, self.current = self.current, None
        if r:
            await self._cancel(r, keep=True)
        self.pending_marks.clear()
        self.drained.set()
        await self.tx.clear()

    async def _cancel(self, r, keep=False):
        if r.cancelled:
            return
        r.cancelled = True
        if r.task and r.task is not asyncio.current_task():
            r.task.cancel()
        await self._close_speaker(r)
        if keep and r.released.is_set():
            if r.final_added:
                if r.tool_ids:
                    self.brain.add_tool_results([{"type": "tool_result", "tool_use_id": i, "is_error": True,
                                                  "content": "Not run: the caller started talking before this happened."} for i in r.tool_ids])
                    r.tool_ids = []
            elif r.said.strip():
                self.brain.add_cut_reply(r.said)
                self._line("ai", r.said.strip(), self.now(), cut=True)

    async def end(self):
        """Hang up once the goodbye has played."""
        self.ending = True
        try:
            await asyncio.wait_for(self.drained.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass
        await asyncio.sleep(0.3)
        await self.tx.hangup()

    async def final_words(self, text, outcome=""):
        if self.ending or self.done:
            return
        self.ending = True
        if self.current:
            await self.barge_in()
        if outcome and not self.result.get("outcome"):
            self.result["outcome"] = outcome
        r = Reply("", False, self.now())
        self.current = r
        r.task = asyncio.current_task()
        await self._run(r, fixed=text)
        await self.end()

    async def _say(self, text):
        r = Reply("", False, self.now())
        self.current = r
        r.task = self._spawn(self._run(r, fixed=text))

    async def _watch(self):
        max_secs = self.cfg["max_secs"]
        warned = False
        while not self.done and not self.ending:
            await asyncio.sleep(1)
            el = self.now()
            if self.held:  # a person is talking: no time limit, no silence checks
                max_secs = max(max_secs, el + 60)
                self.last_activity = time.monotonic()
                continue
            if not warned and el > max_secs - 30:
                warned = True
                self.brain.note("Time is nearly up. Wrap up politely in this reply: say goodbye and use end_call.")
            if el > max_secs + 20:
                self._spawn(self.final_words("I'm sorry, I have to let you go now. Thanks for your time. Goodbye.", outcome=self._retry_outcome()))
                return
            idle = time.monotonic() - self.last_activity
            if self.busy() or self.user_talking or self.spec or idle < SILENCE_SECS:
                continue
            if not self.nudged:
                self.nudged = True
                self.last_activity = time.monotonic()
                await self._say("Are you still there?")
            else:
                self._spawn(self.final_words("It sounds like this isn't a good time. I'll let you go. Goodbye.", outcome=self._retry_outcome()))
                return

    def _line(self, who, text, t, cut=False):
        if who == "ai":
            self.ai_recent = text  # only the latest reply can still be echoing
        line = {"who": who, "text": text, "t": round(t, 1), **({"cut": True} if cut else {})}
        self.lines.append(line)
        self._spawn(db(store.add_line)(self.id, who, text, t, cut))
        self._spawn(self.tx.event({"type": "line", **line}))
