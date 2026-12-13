"""Talking to the AI services: check a saved API key, list Mistral voices, and make
voice samples. Plain REST with requests (like phone/providers.py), so the web image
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

# provider: (name, models URL, headers for a key)
SERVICES = {
    "mistral": ("Mistral", f"{MISTRAL}/models", lambda k: {"Authorization": f"Bearer {k}"}),
    "anthropic": ("Anthropic", "https://api.anthropic.com/v1/models", lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}),
}

# Used when Mistral can't be reached or no key is saved yet. From Mistral's docs (Voxtral 3
# presets, plus the Voxtral 2 "gb_jane_neutral" voice); the live list is better when it works.
PRESET_VOICES = [
    {"id": "gb_jane_neutral", "name": "Jane", "languages": ["en-GB"], "gender": "female", "tags": ["neutral"]},
    {"id": "voice_478", "name": "Sarah", "languages": [], "gender": "", "tags": []},
    {"id": "voice_485", "name": "Eric", "languages": [], "gender": "", "tags": []},
    {"id": "voice_483", "name": "Esmeralda", "languages": [], "gender": "", "tags": []},
    {"id": "voice_447", "name": "Yael", "languages": [], "gender": "", "tags": []},
]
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
        n = len(r.json().get("data") or [])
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


def voices(key, refresh=False):
    """(voices, source, error). source is "mistral" or "presets" (the built-in list, used on any failure)."""
    if not key:
        return [dict(v, slug="", description="", custom=False) for v in PRESET_VOICES], "presets", "Add a Mistral API key to see every voice."
    ck = "aicalls:voices:" + hashlib.sha256(key.encode()).hexdigest()[:16]
    if not refresh and (hit := cache.get(ck)) is not None:
        return hit, "mistral", ""
    try:
        got = mistral_voices(key)
    except ProviderError as e:
        return [dict(v, slug="", description="", custom=False) for v in PRESET_VOICES], "presets", str(e)
    if not got:
        return [dict(v, slug="", description="", custom=False) for v in PRESET_VOICES], "presets", "Mistral returned no voices."
    cache.set(ck, got, 600)
    return got, "mistral", ""


# ---------------- samples ----------------
def sample_path(voice_id, text=SAMPLE_TEXT, model=None):
    model = model or settings.MISTRAL_TTS_MODEL
    h = hashlib.sha256(f"{model}\n{voice_id}\n{text}".encode()).hexdigest()
    return Path(settings.AI_MEDIA_DIR) / "samples" / f"{h}.mp3"


def speech(key, voice_id, text, model=None, fmt="mp3"):
    """Text to speech with POST /v1/audio/speech. Returns the audio bytes."""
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


def sample(key, voice_id):
    """Path to an mp3 of this voice reading SAMPLE_TEXT. Made once, then served from disk."""
    if not VOICE_ID.match(voice_id or ""):
        raise ProviderError("That isn't a voice id.")
    p = sample_path(voice_id)
    if p.exists() and p.stat().st_size:
        return p
    audio = speech(key, voice_id, SAMPLE_TEXT)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".part")
    with os.fdopen(fd, "wb") as f:
        f.write(audio)
    os.replace(tmp, p)
    return p
