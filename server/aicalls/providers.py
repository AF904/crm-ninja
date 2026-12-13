"""Talking to the AI services. For now: check that a saved API key works."""
import requests


class ProviderError(Exception):
    pass


# provider: (name, models URL, headers for a key)
SERVICES = {
    "mistral": ("Mistral", "https://api.mistral.ai/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
    "anthropic": ("Anthropic", "https://api.anthropic.com/v1/models", lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}),
}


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
    if r.status_code in (401, 403):
        raise ProviderError(f"{name} didn't accept the API key.")
    if r.status_code == 429:
        raise ProviderError(f"{name} says too many requests. Try again in a minute.")
    if r.status_code >= 400:
        raise ProviderError(f"{name} said: error {r.status_code}. {_detail(r)}".strip())
    try:
        n = len(r.json().get("data") or [])
    except Exception:
        n = 0
    return f"Connected to {name}." + (f" Your key can use {n} model{'s' if n != 1 else ''}." if n else "")


def _detail(r):
    try:
        j = r.json()
    except Exception:
        return ""
    e = j.get("error") if isinstance(j, dict) else None
    msg = (e.get("message") if isinstance(e, dict) else e) or (j.get("message") if isinstance(j, dict) else "") or ""
    return str(msg)[:200]
