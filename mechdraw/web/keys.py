"""API keys of the person who runs this server. They stay in memory, or, when the person asks for it, in a file that only
this user account can read. A key is never written into a job, a log or an answer of the server."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ..ai.providers import OWN_ADDRESS, PROVIDERS, key_for
from ..files import put_in_place

TYPED: dict[str, str] = {}


def file():
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "mechdraw" / "keys.json"


def _saved():
    try:
        return json.loads(file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(keys):
    f = file()
    if not keys:
        return f.unlink(missing_ok=True)
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    t = f.with_suffix(".tmp")
    t.unlink(missing_ok=True)
    with os.fdopen(os.open(t, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump(keys, out)
    put_in_place(t, f)


def slot(provider, base_url=""):
    """A key belongs to one service at one address, and goes nowhere else."""
    return f"{provider} {base_url.rstrip('/')}" if provider in OWN_ADDRESS else provider


def find(provider, base_url=""):
    """(key, where it comes from: typed, saved, environment or nothing)."""
    s = slot(provider, base_url)
    for key, source in ((TYPED.get(s), "typed"), (_saved().get(s), "saved"), (key_for(provider), "environment")):
        if key:
            return key, source
    return "", ""


def keep(provider, base_url, key, remember):
    s = slot(provider, base_url)
    TYPED[s] = key
    if remember:
        _write(_saved() | {s: key})


def forget(provider, base_url=""):
    s = slot(provider, base_url)
    TYPED.pop(s, None)
    saved = _saved()
    if saved.pop(s, None):
        _write(saved)


def known():
    """{provider: source} for the page. Not the keys."""
    return {p: find(p)[1] for p in PROVIDERS if p not in OWN_ADDRESS or p == "other"}
