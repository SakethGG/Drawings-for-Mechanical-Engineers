"""One question to any AI model: text and pictures in, an object that matches a schema out.

With an API key, Claude is asked through Anthropic's own package. OpenAI, Gemini, Ollama and most others understand the format of OpenAI's
chat completions, so one adapter serves them all. Without a key, Claude Code or Codex asks, with the plan of the person: see programs.py.
Nothing here knows about drawings.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import threading
from urllib.parse import urlsplit

from . import programs
from .programs import PROGRAMS

PROVIDERS = {
    "claude": dict(name="Claude (Anthropic)", base_url="https://api.anthropic.com", env="ANTHROPIC_API_KEY", model="claude-opus-5-6",
                   keys="https://platform.claude.com/settings/keys"),
    "openai": dict(name="OpenAI", base_url="https://api.openai.com/v1", env="OPENAI_API_KEY", model="", keys="https://platform.openai.com/api-keys"),
    "gemini": dict(name="Gemini (Google)", base_url="https://generativelanguage.googleapis.com/v1beta/openai/", env="GEMINI_API_KEY", model="",
                   keys="https://aistudio.google.com/apikey"),
    "ollama": dict(name="Ollama, on this computer", base_url="http://localhost:11434/v1/", env="", model="", keys=""),
    "other": dict(name="Another service (OpenAI format)", base_url="", env="MECHDRAW_AI_KEY", model="", keys=""),
    **{k: dict(name=p["name"], base_url="", env="", model="", keys="") for k, p in PROGRAMS.items()},
}
OWN_ADDRESS = ("ollama", "other")                        # only these take an address from the person
MAX_TOKENS = 32000
EFFORT = "medium"
NOT_FOR_TEXT = re.compile("embed|tts|whisper|dall-e|image|imagen|veo|sora|audio|realtime|moderation|transcri|babbage|davinci|instruct|aqa", re.I)
OLD_CLAUDE = ("claude-haiku-4", "claude-sonnet-4-5", "claude-opus-4-1", "claude-3")        # these know no effort setting
FALLBACK = ("claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5")  # these can hand a declined question to another Claude model


class AIError(Exception):
    """Something the person can act on, in plain words. stop: every other question would fail in the same way."""

    def __init__(self, text, stop=False):
        super().__init__(text)
        self.stop = stop


def NO_KEY(name):
    return AIError(f"Enter an API key for {name} first, or choose Claude Code or Codex, which need none", True)


def check_url(url):
    """The address of a service. A key must not travel over an open line, so plain http is for this computer and the local network."""
    try:
        u = urlsplit(url or "")
        u.port, (u.hostname or "").encode("idna")        # like urlsplit, these raise a ValueError when the address is mistyped
        good = u.scheme in ("http", "https") and u.hostname and not (u.username or u.password) and url.isprintable() and " " not in url
    except ValueError:
        good = False
    if not good:
        raise AIError("The address of the service has to look like https://host/v1")
    if u.scheme == "http":
        try:
            near = ipaddress.ip_address(u.hostname).is_private
        except ValueError:
            near = u.hostname == "localhost" or u.hostname.endswith((".local", ".localhost"))
        if not near:
            raise AIError("Use an https address: over http, others could read the key")
    return url


def key_for(provider, given=""):
    """The key that was typed, or the one in the environment. Each service has a variable of its own, so no key goes to the wrong one."""
    env = PROVIDERS[provider]["env"]
    return given or (os.environ.get(env, "") if env else "")


# ----------------------------------------------------------------- a small schema checker
def fault(v, schema, at="the answer"):
    """The first place where a value does not match a JSON schema, in words, or None. Covers what the schemas here use."""
    kind, t = schema.get("type"), type(v)
    good = dict(object=dict, array=list, string=str, boolean=bool)
    if kind in good and t is not good[kind] or kind in ("number", "integer") and t not in (int, float):
        return f"{at} must be of type {kind}"
    if "enum" in schema and v not in schema["enum"]:
        return f"{at} must be one of {', '.join(map(str, schema['enum']))}"
    if kind == "object":
        for k in schema["required"]:
            if k not in v:
                return f"{at}: {k} is missing"
        for k, q in v.items():
            if k in schema["properties"]:
                bad = fault(q, schema["properties"][k], f"{at}.{k}")
                if bad:
                    return bad
    if kind == "array":
        return next(filter(None, (fault(q, schema["items"], f"{at}[{i}]") for i, q in enumerate(v))), None)
    return None


def read_json(text):
    """The object in a reply, also when a model wraps it in a code block or adds a sentence."""
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("there is no JSON object in it")
    return json.loads(text[a:b + 1])


# ------------------------------------------------------------------------------ clients
class Client:
    automatic = False                                    # it can choose a model by itself

    def __init__(self, provider, model="", key="", base_url=""):
        if provider not in PROVIDERS:
            raise AIError(f"Unknown provider {provider!r}. There are {', '.join(PROVIDERS)}")
        P = PROVIDERS[provider]
        if base_url and provider not in OWN_ADDRESS:
            raise AIError(f"{P['name']} has a fixed address. For another one, choose {PROVIDERS['other']['name']!r}")
        self.provider, self.name, self.model = provider, P["name"], model or P["model"]
        self.key, self.base_url = key_for(provider, key), "" if provider in PROGRAMS else check_url(base_url or P["base_url"])
        self.calls = self.input_tokens = self.output_tokens = 0
        self.blind = False                               # the model turned out not to take pictures
        self.level, self._lock = 0, threading.Lock()     # which way of asking for JSON works: 0 is the strictest

    @property
    def who(self):
        """Who answers, inside a sentence."""
        return self.model

    @property
    def by(self):
        """Who has answered, for the record."""
        return f"{self.name}, {self.model}"

    # -- to be given by the adapters
    def _send(self, system, text, images, schema, name, level):
        """Returns (text of the reply, input tokens, output tokens)."""
        raise NotImplementedError

    def models(self):
        """Names of the models that this key can use."""
        raise NotImplementedError

    # -- the same for all
    def ask(self, system, text, images, schema, name):
        """images: PNG files as bytes. Returns an object that matches the schema."""
        if not (self.model or self.automatic):
            raise AIError("Choose a model first", stop=True)
        extra, why = "", ""
        for _ in range(2):
            reply = self._try(system, text + extra, images, schema, name)
            try:
                v = read_json(reply)
                why = fault(v, schema)
            except ValueError as e:
                why = f"it is not valid JSON: {e}"
            if not why:
                return v
            extra = f"\n\nYour last reply could not be used: {why}. Reply with the complete JSON object only."
        raise AIError(f"{self.who} did not answer in the form that is needed ({why}). A larger model may do better")

    def _try(self, system, text, images, schema, name):
        """Newer services enforce the schema. For others the schema goes into the text; a model without eyes gets no pictures."""
        while True:
            level, blind = self.level, self.blind
            t = text if level == 0 else f"{text}\n\nReply with one JSON object that matches this schema, and nothing else:\n{json.dumps(schema)}"
            try:
                reply, i, o = self._send(system, t, [] if blind else images, schema, name, level)
            except Refused as e:                         # 400: this way of asking is not understood
                with self._lock:
                    if (level, blind) != (self.level, self.blind):
                        continue                         # another thread has moved on already
                    if images and not blind and any(w in str(e).lower() for w in ("image", "vision", "multimodal", "modalit")):
                        self.blind = True
                    elif level < 2:
                        self.level += 1
                    else:
                        raise AIError(f"{self.name} refused the request: {self._clean(e)}", True) from None
                continue
            with self._lock:
                self.calls, self.input_tokens, self.output_tokens = self.calls + 1, self.input_tokens + i, self.output_tokens + o
            return reply

    def _clean(self, e):
        t = " ".join(str(getattr(e, "message", "") or e).split())[:300]
        return t.replace(self.key, "***") if self.key else t

    def _explain(self, sdk, e):
        """What a failed request means for the person. Most specific first."""
        if isinstance(e, sdk.AuthenticationError):
            return AIError(f"{self.name} does not accept this key. Check it, or make a new one", True)
        if isinstance(e, sdk.PermissionDeniedError):
            return AIError(f"This key may not use {self.model or 'this service'}: {self._clean(e)}", True)
        if isinstance(e, sdk.NotFoundError):
            return AIError(f"{self.name} has no model {self.model!r}: {self._clean(e)}", True)
        if getattr(e, "status_code", 0) in (402, 429):
            return AIError(f"{self.name} says that the limit or the credit of this key is used up: {self._clean(e)}", True)
        if isinstance(e, sdk.APIStatusError):
            return AIError(f"{self.name} answered with error {e.status_code}: {self._clean(e)}")
        if isinstance(e, sdk.APIConnectionError):
            return AIError(f"No connection to {urlsplit(self.base_url).hostname}. " + ("Is Ollama running?" if self.provider == "ollama" else "Check the internet connection and the address"), True)
        return AIError(f"{self.name}: {self._clean(e)}")


class Refused(Exception):
    """The service did not understand the request as it was put."""


class Claude(Client):
    def _client(self):
        import anthropic
        kw = dict(api_key=self.key) if self.key else {}  # without a key the package looks for a sign-in of its own
        return anthropic, anthropic.Anthropic(base_url=self.base_url, max_retries=3, **kw)

    def _send(self, system, text, images, schema, name, level):
        sdk, c = self._client()
        content = [dict(type="image", source=dict(type="base64", media_type="image/png", data=base64.b64encode(p).decode())) for p in images]
        kw = dict(model=self.model, max_tokens=MAX_TOKENS, system=system, messages=[dict(role="user", content=content + [dict(type="text", text=text)])])
        config = dict(format=dict(type="json_schema", schema=schema)) if level == 0 else {}
        if level < 2 and not self.model.startswith(OLD_CLAUDE):
            config["effort"] = EFFORT
        if config:
            kw["output_config"] = config
        if level < 2 and self.model.startswith(FALLBACK):
            kw |= dict(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        for _ in range(2):
            try:
                with c.beta.messages.stream(**kw) as s:
                    m = s.get_final_message()
            except sdk.BadRequestError as e:
                raise Refused(self._clean(e)) from None
            except (sdk.APIError, sdk.AnthropicError, TypeError) as e:          # TypeError: the package found no way to sign in
                if isinstance(e, TypeError) and "auth" not in str(e).lower():
                    raise
                raise NO_KEY("Claude") if isinstance(e, TypeError) else self._explain(sdk, e) from None
            if m.stop_reason != "schema_enforcement_failed":                    # rare, and asking again usually helps
                break
        if m.stop_reason == "refusal":
            raise AIError(f"{self.model} declined to answer")
        if m.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise AIError(f"The answer of {self.model} was cut off because it became too long")
        return "".join([b.text for b in m.content if b.type == "text"][-1:]), m.usage.input_tokens, m.usage.output_tokens

    def models(self):
        sdk, c = self._client()
        try:
            return [m.id for m in c.models.list(limit=100)]
        except (sdk.APIError, sdk.AnthropicError, TypeError) as e:
            raise self._explain(sdk, e) if isinstance(e, sdk.APIError) else NO_KEY("Claude") from None


class OpenAIFormat(Client):
    def _client(self):
        import openai
        if not self.key and self.provider in ("openai", "gemini"):
            raise NO_KEY(self.name)
        return openai, openai.OpenAI(api_key=self.key or "none", base_url=self.base_url, max_retries=3, timeout=900)

    def _send(self, system, text, images, schema, name, level):
        sdk, c = self._client()
        content = [dict(type="text", text=text)]
        content += [dict(type="image_url", image_url=dict(url="data:image/png;base64," + base64.b64encode(p).decode())) for p in images]
        form = [dict(type="json_schema", json_schema=dict(name=name, strict=True, schema=schema)), dict(type="json_object"), None][level]
        try:
            r = c.chat.completions.create(model=self.model, messages=[dict(role="system", content=system), dict(role="user", content=content if images else text)],
                                          **(dict(response_format=form) if form else {}))
        except (sdk.BadRequestError, sdk.UnprocessableEntityError) as e:
            raise Refused(self._clean(e)) from None
        except sdk.APIError as e:
            raise self._explain(sdk, e) from None
        if not r.choices:
            raise AIError(f"{self.model} gave an empty answer")
        q = r.choices[0]
        if getattr(q.message, "refusal", None) or q.finish_reason == "content_filter":
            raise AIError(f"{self.model} declined to answer")
        if q.finish_reason == "length":
            raise AIError(f"The answer of {self.model} was cut off because it became too long")
        u = r.usage
        return q.message.content or "", u.prompt_tokens if u else 0, u.completion_tokens if u else 0

    def models(self):
        sdk, c = self._client()
        try:
            return sorted(m.id.removeprefix("models/") for m in c.models.list() if not NOT_FOR_TEXT.search(m.id))
        except sdk.APIError as e:
            raise self._explain(sdk, e) from None


class Installed(Client):
    """Claude Code or Codex on this computer, where the person is signed in. No key, and one process for each question."""
    automatic = True

    def __init__(self, provider, model="", key="", base_url=""):
        super().__init__(provider, model, "", base_url)
        self.used = ""
        try:
            programs.usable(provider, model)
        except programs.Trouble as e:
            raise AIError(str(e), True) from None

    who = property(lambda self: self.name)
    by = property(lambda self: ", ".join(filter(None, (self.name, self.used or self.model))))

    def _send(self, system, text, images, schema, name, level):
        try:
            reply, used, i, o = programs.ask(self.provider, system, text, images, schema if level == 0 else None, self.model)
        except programs.Trouble as e:
            if e.old and level == 0:
                raise Refused(str(e)) from None
            raise AIError(str(e), e.stop) from None
        self.used = used or self.used
        return reply, i, o

    def models(self):
        return [m["id"] for m in programs.ready(self.provider)["models"]]


def connect(provider, model="", key="", base_url=""):
    return (Claude if provider == "claude" else Installed if provider in PROGRAMS else OpenAIFormat)(provider, model, key, base_url)
