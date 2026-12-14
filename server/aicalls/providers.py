"""Talking to the AI services: check a saved API key, list Mistral or ElevenLabs voices, and make
voice samples. The voice service in use (Mistral or ElevenLabs) is AISettings.speech_provider. Plain REST with requests (like phone/providers.py), so the web image
needs no new packages."""
import base64
import hashlib
import os
import re
import tempfile
from pathlib import Path

import requests
from django.conf import settings
from django.core.cache import cache


class ProviderError(Exception):
    pass


MISTRAL = "https://api.mistral.ai/v1"
ELEVEN = "https://api.elevenlabs.io"

# provider: (name, models URL, headers for a key)
SERVICES = {
    "mistral": ("Mistral", f"{MISTRAL}/models", lambda k: {"Authorization": f"Bearer {k}"}),
    "anthropic": ("Anthropic", "https://api.anthropic.com/v1/models", lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}),
    "elevenlabs": ("ElevenLabs", f"{ELEVEN}/v1/models", lambda k: {"xi-api-key": k}),
}
SPEECH_NAMES = {"mistral": "Mistral", "elevenlabs": "ElevenLabs"}

# Used when Mistral can't be reached or no key is saved yet. From Mistral's docs (Voxtral 3
# presets, plus the Voxtral 2 "gb_jane_neutral" voice); the live list is better when it works.
PRESET_VOICES = [
    {"id": "gb_jane_neutral", "name": "Jane", "languages": ["en-GB"], "gender": "female", "tags": ["neutral"]},
    {"id": "voice_478", "name": "Sarah", "languages": [], "gender": "", "tags": []},
    {"id": "voice_485", "name": "Eric", "languages": [], "gender": "", "tags": []},
    {"id": "voice_483", "name": "Esmeralda", "languages": [], "gender": "", "tags": []},
    {"id": "voice_447", "name": "Yael", "languages": [], "gender": "", "tags": []},
]
# ElevenLabs' premade voices, shown when the live list can't be loaded.
ELEVEN_PRESETS = [
    {"id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel", "gender": "female", "tags": ["calm", "american"]},
    {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah", "gender": "female", "tags": ["soft", "american"]},
    {"id": "FGY2WhTYpPnrIDTdsKH5", "name": "Laura", "gender": "female", "tags": ["upbeat", "american"]},
    {"id": "cgSgspJ2msm6clMCkdW9", "name": "Jessica", "gender": "female", "tags": ["expressive", "american"]},
    {"id": "XrExE9yKIg1WjnnlVkGX", "name": "Matilda", "gender": "female", "tags": ["friendly", "american"]},
    {"id": "Xb7hH8MSUJpSbSDYk0k2", "name": "Alice", "gender": "female", "tags": ["confident", "british"]},
    {"id": "pFZP5JQG7iQjIQuC4Bku", "name": "Lily", "gender": "female", "tags": ["warm", "british"]},
    {"id": "pNInz6obpgDQGcFmaJgB", "name": "Adam", "gender": "male", "tags": ["deep", "american"]},
    {"id": "TX3LPaxmHKxFdv7VOQHJ", "name": "Liam", "gender": "male", "tags": ["articulate", "american"]},
    {"id": "cjVigY5qzO86Huf0OWal", "name": "Eric", "gender": "male", "tags": ["friendly", "american"]},
    {"id": "iP95p4xoKVk53GoZ742B", "name": "Chris", "gender": "male", "tags": ["casual", "american"]},
    {"id": "nPczCjzI2devNBz1zQrb", "name": "Brian", "gender": "male", "tags": ["deep", "american"]},
    {"id": "JBFqnCBsd6RMkjVDRZzb", "name": "George", "gender": "male", "tags": ["warm", "british"]},
    {"id": "onwK4e9ZLuTAKqWW03F9", "name": "Daniel", "gender": "male", "tags": ["authoritative", "british"]},
    {"id": "IKne3meq5aSn9XLyUdCD", "name": "Charlie", "gender": "male", "tags": ["natural", "australian"]},
]
FALLBACK_VOICE = {"mistral": "voice_478", "elevenlabs": "21m00Tcm4TlvDq8ikWAM"}  # used when nothing else is set
ELEVEN_VOICE_ID = re.compile(r"^[A-Za-z0-9]{20}$")
VOICE_ID = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")
SAMPLE_TEXT = "Hi, I'm an AI assistant. This is how I sound on a phone call. How can I help you today?"


def _err(name, r):
    if r.status_code in (401, 403):
        return ProviderError(f"{name} didn't accept the API key.")
    if r.status_code == 429:
        return ProviderError(f"{name} says too many requests. Try again in a minute.")
    return ProviderError(f"{name} said: error {r.status_code}. {_detail(r)}".strip())


def _detail(r):
    try:
        j = r.json()
    except Exception:
        return ""
    if not isinstance(j, dict):
        return ""
    e = j.get("error") or j.get("detail") or j.get("message") or ""
    if isinstance(e, dict):
        e = e.get("message") or ""
    if isinstance(e, list):
        e = "; ".join(str(x.get("msg", x)) if isinstance(x, dict) else str(x) for x in e)
    return str(e)[:200]


def test(provider, key):
    """List the models the key can use. Returns a friendly message, or raises ProviderError."""
    if provider not in SERVICES:
        raise ProviderError("Unknown AI service.")
    name, url, headers = SERVICES[provider]
    if not key:
        raise ProviderError(f"Enter a {name} API key first.")
    try:
        r = requests.get(url, headers=headers(key), timeout=15)
    except Exception as e:
        raise ProviderError(f"Couldn't reach {name}: {e}")
    if r.status_code >= 400:
        raise _err(name, r)
    try:
        j = r.json()
        n = len(j if isinstance(j, list) else (j.get("data") or []))
    except Exception:
        n = 0
    return f"Connected to {name}." + (f" Your key can use {n} model{'s' if n != 1 else ''}." if n else "")


# ---------------- voices ----------------
def _voice(v):
    return {"id": str(v.get("id") or ""), "name": v.get("name") or v.get("slug") or str(v.get("id")), "slug": v.get("slug") or "",
            "languages": [str(x) for x in (v.get("languages") or [])], "gender": v.get("gender") or "",
            "tags": [str(x) for x in (v.get("tags") or [])], "description": v.get("description") or "",
            "custom": v.get("type") == "custom" or bool(v.get("user_id"))}


def mistral_voices(key):
    """Every voice the key can use (presets and the account's own), from GET /v1/audio/voices."""
    out, offset = [], 0
    for _ in range(10):  # 100 per page; stop after 1,000 voices
        try:
            r = requests.get(f"{MISTRAL}/audio/voices", params={"limit": 100, "offset": offset, "type": "all"},
                             headers={"Authorization": f"Bearer {key}"}, timeout=15)
        except Exception as e:
            raise ProviderError(f"Couldn't reach Mistral: {e}")
        if r.status_code >= 400:
            raise _err("Mistral", r)
        try:
            j = r.json()
            items = j.get("items") or []
        except Exception:
            raise ProviderError("Mistral sent a voice list we couldn't read.")
        out += [_voice(v) for v in items if v.get("id")]
        offset += len(items)
        if not items or offset >= int(j.get("total") or 0):
            break
    return out


def _presets(provider):
    if provider == "elevenlabs":
        return [dict(v, languages=["en"], slug="", description="", custom=False) for v in ELEVEN_PRESETS]
    return [dict(v, slug="", description="", custom=False) for v in PRESET_VOICES]


def voice_fits(provider, voice_id):
    """Does this voice id belong to this voice service? ElevenLabs ids are 20 letters and digits;
    Mistral's look like voice_478, gb_jane_neutral or a UUID. A campaign keeps one voice id, so after
    switching services its old voice is skipped instead of failing the call."""
    if not voice_id:
        return False
    return bool(ELEVEN_VOICE_ID.match(voice_id)) == (provider == "elevenlabs")


def voices(key, refresh=False, provider="mistral"):
    """(voices, source, error). source is the provider ("mistral" / "elevenlabs") or "presets" (the built-in list, used on any failure)."""
    name = SPEECH_NAMES.get(provider, "Mistral")
    if not key:
        return _presets(provider), "presets", f"Add a {name} API key to see every voice."
    ck = f"aicalls:voices:{provider}:" + hashlib.sha256(key.encode()).hexdigest()[:16]
    if not refresh and (hit := cache.get(ck)) is not None:
        return hit, provider, ""
    try:
        got = eleven_voices(key) if provider == "elevenlabs" else mistral_voices(key)
    except ProviderError as e:
        return _presets(provider), "presets", str(e)
    if not got:
        return _presets(provider), "presets", f"{name} returned no voices."
    cache.set(ck, got, 600)
    return got, provider, ""


def _eleven_voice(v):
    labels = v.get("labels") or {}
    langs = [str(x.get("language") or x.get("locale") or "") for x in (v.get("verified_languages") or []) if isinstance(x, dict)]
    langs = list(dict.fromkeys(x for x in langs if x)) or ([labels["language"]] if labels.get("language") else [])
    tags = [str(labels[k]) for k in ("accent", "age", "descriptive", "description", "use_case") if labels.get(k)]
    return {"id": str(v.get("voice_id") or ""), "name": v.get("name") or str(v.get("voice_id")), "slug": "", "languages": langs,
            "gender": labels.get("gender") or "", "tags": tags, "description": v.get("description") or "",
            "custom": (v.get("category") or "premade") not in ("premade", "")}


def eleven_voices(key):
    """Every voice in the ElevenLabs account (premade, cloned, designed, added from the library), from GET /v2/voices."""
    out, token = [], None
    for _ in range(10):  # 100 per page; stop after 1,000 voices
        params = {"page_size": 100, "include_total_count": "false"}
        if token:
            params["next_page_token"] = token
        try:
            r = requests.get(f"{ELEVEN}/v2/voices", params=params, headers={"xi-api-key": key}, timeout=15)
        except Exception as e:
            raise ProviderError(f"Couldn't reach ElevenLabs: {e}")
        if r.status_code >= 400:
            raise _err("ElevenLabs", r)
        try:
            j = r.json()
            items = j.get("voices") or []
        except Exception:
            raise ProviderError("ElevenLabs sent a voice list we couldn't read.")
        out += [_eleven_voice(v) for v in items if v.get("voice_id")]
        token = j.get("next_page_token")
        if not j.get("has_more") or not token:
            break
    return out


# ---------------- samples ----------------
def tts_model(provider):
    return settings.ELEVENLABS_TTS_MODEL if provider == "elevenlabs" else settings.MISTRAL_TTS_MODEL


def sample_path(voice_id, text=SAMPLE_TEXT, model=None):
    model = model or settings.MISTRAL_TTS_MODEL
    h = hashlib.sha256(f"{model}\n{voice_id}\n{text}".encode()).hexdigest()
    return Path(settings.AI_MEDIA_DIR) / "samples" / f"{h}.mp3"


def speech(key, voice_id, text, model=None, fmt="mp3"):
    """Mistral text to speech with POST /v1/audio/speech. Returns the audio bytes."""
    if not key:
        raise ProviderError("Add a Mistral API key in Admin > AI calling first.")
    try:
        r = requests.post(f"{MISTRAL}/audio/speech", headers={"Authorization": f"Bearer {key}"}, timeout=45,
                          json={"model": model or settings.MISTRAL_TTS_MODEL, "input": text, "voice_id": voice_id, "response_format": fmt})
    except Exception as e:
        raise ProviderError(f"Couldn't reach Mistral: {e}")
    if r.status_code >= 400:
        raise _err("Mistral", r)
    try:
        audio = base64.b64decode(r.json()["audio_data"])
    except Exception:
        raise ProviderError("Mistral sent audio we couldn't read.")
    if not audio:
        raise ProviderError("Mistral sent no audio.")
    return audio


def eleven_speech(key, voice_id, text, model=None):
    """ElevenLabs text to speech with POST /v1/text-to-speech/{voice_id}. Returns mp3 bytes."""
    if not key:
        raise ProviderError("Add an ElevenLabs API key in Admin > AI calling first.")
    try:
        r = requests.post(f"{ELEVEN}/v1/text-to-speech/{voice_id}", params={"output_format": "mp3_44100_128"},
                          headers={"xi-api-key": key, "Accept": "audio/mpeg"}, timeout=45,
                          json={"text": text, "model_id": model or settings.ELEVENLABS_TTS_MODEL})
    except Exception as e:
        raise ProviderError(f"Couldn't reach ElevenLabs: {e}")
    if r.status_code >= 400:
        raise _err("ElevenLabs", r)
    if not r.content or "json" in (r.headers.get("content-type") or ""):
        raise ProviderError("ElevenLabs sent no audio.")
    return r.content


def sample(key, voice_id, provider="mistral"):
    """Path to an mp3 of this voice reading SAMPLE_TEXT. Made once, then served from disk."""
    if not VOICE_ID.match(voice_id or ""):
        raise ProviderError("That isn't a voice id.")
    model = tts_model(provider)
    p = sample_path(voice_id, model=model)
    if p.exists() and p.stat().st_size:
        return p
    audio = eleven_speech(key, voice_id, SAMPLE_TEXT, model) if provider == "elevenlabs" else speech(key, voice_id, SAMPLE_TEXT, model)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".part")
    with os.fdopen(fd, "wb") as f:
        f.write(audio)
    os.replace(tmp, p)
    return p
