"""Claude Code and Codex: the programs of Anthropic and OpenAI that a person has installed and signed in to with a plan. Through them a model
answers without an API key.

Both are agents that normally run commands and edit files. Here all of that is switched off, and so are the settings, skills and connections of
the person. `ask` puts one question with pictures and gets an object back. `talk` gives the command line for one message of the chat, where the
program has the tools of Mechdraw and no others. Mechdraw starts the program as it is and sees no password, key or account name. What it does is
charged to whatever the person is signed in with.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import children

PROGRAMS = {
    "claude-code": dict(name="Claude Code", says="Claude", maker="Anthropic", plan="Claude plan", file="claude", env="MECHDRAW_CLAUDE", sign_in="claude", update="claude update",
                        install="https://code.claude.com/docs/en/setup", extension="anthropic.claude-code-*/resources/native-binary"),
    "codex": dict(name="Codex", says="Codex", maker="OpenAI", plan="ChatGPT plan", file="codex", env="MECHDRAW_CODEX", sign_in="codex login", update="codex update",
                  install="https://learn.chatgpt.com/docs/codex/cli", extension="openai.chatgpt-*/bin/*"),
}
LIMIT = float(os.environ.get("MECHDRAW_CHAT_SECONDS", "1800"))         # for one answer in the chat, and so for one tool too
QUESTION = 900                                           # seconds for one question without tools
MODEL = re.compile(r"[A-Za-z0-9][\w.:\[\]-]{0,79}")
KNOWN: dict[str, tuple] = {}                             # {program: (when, state)}
# what another program of this kind around Mechdraw has set for its own children. How the person signs in stays.
ITS_OWN = re.compile(r"CLAUDECODE|CLAUDE_(PID|EFFORT|AGENT_SDK_VERSION)|CLAUDE_CODE_(?!OAUTH_TOKEN$|USE_|SKIP_\w+_AUTH$|CLIENT_|GIT_BASH_PATH$)\w+"
                     r"|CODEX_(?!HOME$|SQLITE_HOME$|API_KEY$|ACCESS_TOKEN$|AUTH$|CA_CERTIFICATE$)\w+")
INSTEAD = {"claude-code": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"), "codex": ("CODEX_API_KEY",)}      # with one of these a program would charge a key and not the plan
CLAUDE = ("-p", "--tools", "", "--strict-mcp-config", "--permission-prompts", "none", "--setting-sources", "", "--disable-slash-commands", "--system-prompt-file", "prompt.txt")
# Codex has a switch for each of its tools. Settings that a version does not know are ignored. What is left is a tool that edits files, and the sandbox refuses every edit.
CODEX = {"approval_policy": "never", "sandbox_mode": "read-only", "web_search": "disabled", "project_doc_max_bytes": 0, "skills.include_instructions": False, "skills.bundled.enabled": False,
         "include_environment_context": False, "include_permissions_instructions": False, "include_apps_instructions": False, "agents.enabled": False,
         "tools.experimental_request_user_input.enabled": False, "tools.update_plan.enabled": False, "model_reasoning_effort": "medium",
         **{f"features.{f}": False for f in ("shell_tool unified_exec view_image goals multi_agent multi_agent_v2 apps plugins remote_plugin plugin_sharing tool_suggest skill_search image_generation "
                                             "browser_use browser_use_external in_app_browser computer_use hooks memories sleep_tool shell_snapshot mentions_v2 workspace_dependencies "
                                             "skill_mcp_dependency_install").split()}}
PLACES = () if os.name == "nt" else ("/opt/homebrew/bin", "/usr/local/bin")            # Homebrew and others. Under Windows anybody could put a program into such a folder
FORBIDDEN = {"command_execution": "run a command", "file_change": "change a file", "web_search": "search the web"}         # by Codex, if a later version should find a way


class Trouble(Exception):
    """What went wrong, in words for the person. stop: every other question would fail in the same way. old: the program does not know this way of asking."""

    def __init__(self, text, stop=False, old=False):
        super().__init__(text)
        self.stop, self.old = stop, old


# ------------------------------------------------------- the programs and their state
def find(which):
    """Where the program is, or nothing. An application started from the Dock has a short PATH, so the usual places are tried too, and last the copy
    that the extension for VS Code brings along."""
    P = PROGRAMS[which]
    if os.environ.get(P["env"]):
        return shutil.which(os.environ[P["env"]]) or ""
    home, number = Path.home(), lambda d: [int(n) for n in re.findall(r"\d+", (re.search(r"-(\d[\d.]*)", d.parents[1].name) or [""])[0])]
    more = [home / ".local" / "bin", home / ".claude" / "local", home / "AppData" / "Roaming" / "npm", *map(Path, PLACES),
            home / ".npm-global" / "bin", home / ".volta" / "bin", home / ".bun" / "bin", *sorted((home / ".nvm" / "versions" / "node").glob("*/bin"), reverse=True),
            *(d for e in (".vscode", ".vscode-insiders", ".cursor", ".windsurf") for d in sorted((home / e / "extensions").glob(P["extension"]), key=number, reverse=True))]
    return shutil.which(P["file"]) or next((f for d in more if (f := shutil.which(P["file"], path=str(d)))), "")


def start(which):
    """The first words of its command line. npm puts a command file in front of a program, and Windows reads what is given to such a file once more, where < & % and quotes mean something
    else. So what stands in the file is started without it: a program, or a script for node."""
    exe = Path(find(which))
    if exe.suffix.lower() == ".cmd":
        for inside in reversed(re.findall(r'"%(?:~dp0|dp0%)\\([^"]+)"', exe.read_text(encoding="utf-8", errors="replace"))):
            f = exe.parent.joinpath(*inside.split("\\"))
            node = shutil.which("node", path=os.pathsep.join([str(exe.parent), os.environ.get("PATH", "")])) if f.suffix in (".js", ".cjs", ".mjs") else ""
            if f.is_file() and (node or f.suffix == ".exe" and f.stem != "node"):
                return [*filter(None, [node]), str(f)]
    return [str(exe)]


def environment(which):
    """What the program finds around it. If the person is signed in with a plan, a key that lies there for something else is left out."""
    plan = KNOWN.get(which, (0, {}))[1].get("by_plan")
    env = {k: v for k, v in os.environ.items() if not ITS_OWN.fullmatch(k) and not (plan and k in INSTEAD[which])}
    path = env.get("PATH", "").split(os.pathsep)
    more = [str(Path(find(which) or sys.executable).parent), *PLACES]                          # one from npm needs to find node
    env["PATH"] = os.pathsep.join(path + [p for p in more if p not in path])
    if which == "claude-code":
        env |= {"MCP_TOOL_TIMEOUT": str(int(LIMIT * 1000)), "MAX_MCP_OUTPUT_TOKENS": "60000", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
    return env


def ready(which, again=False):
    """Is it installed, is somebody signed in, does that use a plan, and which models are there? Who it is stays unread."""
    at, state = KNOWN.get(which, (0, None))
    if again or not state or time.time() - at > (600 if state["signed_in"] else 5):
        KNOWN.pop(which, None)
        P, exe = PROGRAMS[which], find(which)
        state = {k: P[k] for k in ("name", "says", "maker", "plan", "sign_in", "install")} | dict(id=which, installed=bool(exe), signed_in=False, by_plan=False, models=[])
        if exe:
            try:
                state |= (_claude if which == "claude-code" else _codex)(
                    lambda *a: children.run([*start(which), *a], 20, stdin=subprocess.DEVNULL, env=environment(which)))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        KNOWN[which] = time.time(), state
    return state


def _claude(run):
    d = json.loads(run("auth", "status").stdout)
    if not isinstance(d, dict):
        return {}
    return dict(signed_in=d.get("loggedIn") is True, by_plan=d.get("authMethod") == "claude.ai" and not os.environ.get("ANTHROPIC_BASE_URL"),
                models=[dict(id=m, name=m.capitalize()) for m in ("fable", "opus", "sonnet", "haiku")])             # always the newest of its kind


def _codex(run):
    r = run("login", "status")
    state = dict(signed_in=r.returncode == 0, by_plan="ChatGPT" in r.stdout + r.stderr)
    if state["signed_in"]:
        try:
            have = [m for m in json.loads(run("debug", "models").stdout)["models"] if m.get("visibility") == "list"]
            state["models"] = [dict(id=m["slug"], name=m.get("display_name") or m["slug"]) for m in sorted(have, key=lambda m: m.get("priority", 99))]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
            pass                                         # without the list there is still the model that it takes by itself
    return state


def known(again=False):
    """The state of all programs, for the page."""
    with ThreadPoolExecutor(len(PROGRAMS)) as pool:
        return list(pool.map(lambda w: ready(w, again), PROGRAMS))


def usable(which, model=""):
    """Raises Trouble when nothing can be asked at the moment."""
    P, state = PROGRAMS[which], ready(which)
    if not state["installed"]:
        raise Trouble(f"{P['name']} is not installed on this computer", True)
    if not state["signed_in"]:
        raise trouble(which, "not logged in")
    if model and not MODEL.fullmatch(model):
        raise Trouble("This is not the name of a model", True)


def trouble(which, text, log=False):
    """What the program says about a problem, for somebody who does not sit in a terminal. log: the text is what it wrote on its way out, and only the last line is worth showing."""
    P, t = PROGRAMS[which], text.strip()
    for _ in range(2):                                   # some messages are JSON, with the text one or two levels down
        try:
            d = json.loads(t)
            d = d.get("error") or d.get("detail") or d
            t = d.get("message") or t if isinstance(d, dict) else str(d)
        except (ValueError, AttributeError):
            break
    if re.search(r"/login|not logged in|unauthorized|\b401\b|(log|sign) in again|authentication_error|token (has )?expired", t, re.I):
        KNOWN.pop(which, None)
        return Trouble(f"{P['name']} is not signed in. Type {P['sign_in']} in a terminal and sign in there, then check again.", True)
    if re.search(r"unknown option|unexpected argument", t):
        return Trouble(f"This {P['name']} is too old. Type {P['update']} in a terminal, then try again.", True, True)
    if re.search(r"failed to initialize", t):
        return Trouble(f"The tools of Mechdraw did not start, so {P['says']} cannot see the set. Restart Mechdraw and try again.", True)
    if log:
        t = (t.splitlines() or [""])[-1]
    return Trouble(t[:600] or f"{P['name']} ended without an answer.", bool(re.search(r"\blimit\b|\bcredits?\b|\bquota\b|not supported when|may not exist", t, re.I)))


# ------------------------------------------------------------------- how they are started
def _toml(v):
    if isinstance(v, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {_toml(w)}" for k, w in v.items()) + "}"
    return "[" + ", ".join(map(_toml, v)) + "]" if isinstance(v, (list, tuple)) else json.dumps(v, ensure_ascii=False)


def _settings(folder, model, **more):
    c = CODEX | {"model_instructions_file": str(Path(folder).resolve() / "prompt.txt")} | ({"model": model} if model else {}) | more
    return ["--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", *(q for k, v in c.items() for q in ("-c", f"{k}={_toml(v)}"))]


def talk(which, folder, prompt, server, session="", model=""):
    """The command line for one message of a conversation. It is run in `folder` and takes the message from its standard input. server: what starts the tools, as command, args, env."""
    (folder / "prompt.txt").write_text(prompt, encoding="utf-8")
    if which == "claude-code":
        (folder / "tools.json").write_text(json.dumps({"mcpServers": {"mechdraw": server}}), encoding="utf-8")
        return [*start(which), *CLAUDE, "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--mcp-config", "tools.json", "--allowedTools", "mcp__mechdraw",
                *(["--model", model] if model else []), *(["--resume", session] if session else [])]
    tools = server | dict(required=True, startup_timeout_sec=60, tool_timeout_sec=int(LIMIT), default_tools_approval_mode="approve")
    return [*start(which), "exec", *(["resume"] if session else []), "--json", *_settings(folder, model, tool_output_token_limit=60000, **{"mcp_servers.mechdraw": tools}), *([session] if session else []), "-"]


def event(line):
    """One line of the output of either program, or nothing when it is not one of its messages."""
    try:
        e = json.loads(line)
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


def forbidden(e):
    """What Codex has started to do although it is switched off, in words, or nothing."""
    return FORBIDDEN.get((e.get("item") or {}).get("type")) if str(e.get("type")).startswith("item.") else None


def ask(which, system, text, images=(), schema=None, model=""):
    """One question, in a process of its own that starts in an empty folder. images: PNG files as bytes. schema: the form of the answer. Without one, nothing is used that an
    older version of the program may not know. Returns (answer, name of the model if the program tells it, tokens in, tokens out)."""
    if not find(which):
        raise Trouble(f"{PROGRAMS[which]['name']} is not installed on this computer", True)
    with tempfile.TemporaryDirectory(prefix="mechdraw-ask-", ignore_cleanup_errors=True) as box:
        box = Path(box)
        (box / "prompt.txt").write_text(system, encoding="utf-8")
        if which == "claude-code":
            args = [*CLAUDE, "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-session-persistence", *(["--model", model] if model else []),
                    *(["--effort", "medium", "--json-schema", json.dumps(schema)] if schema else [])]
            content = [dict(type="image", source=dict(type="base64", media_type="image/png", data=base64.b64encode(p).decode())) for p in images] + [dict(type="text", text=text)]
            given = json.dumps(dict(type="user", message=dict(role="user", content=content))) + "\n"
        else:
            for n, p in enumerate(images, 1):
                (box / f"{n}.png").write_bytes(p)
            if schema:
                (box / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            args = ["exec", *(q for n in range(1, len(images) + 1) for q in ("-i", f"{n}.png")), "--json", "--ephemeral", *(["--output-schema", "schema.json"] if schema else []), *_settings(box, model), "-"]
            given = text
        try:
            r = children.run([*start(which), *args], QUESTION, input=given, cwd=box, env=environment(which))
        except subprocess.TimeoutExpired:
            raise Trouble(f"{PROGRAMS[which]['name']} did not answer within {QUESTION // 60} minutes") from None
        except OSError as e:
            raise Trouble(f"{PROGRAMS[which]['name']} could not be started: {e.strerror or e}", True) from None
    events = [e for line in r.stdout.splitlines() if (e := event(line))]
    silent = lambda: trouble(which, r.stderr.strip() or r.stdout.strip(), log=True)              # it ended before it said anything
    if which == "claude-code":
        end = next((e for e in reversed(events) if e.get("type") == "result"), None)
        if not end:
            raise silent()
        if end.get("is_error"):
            raise trouble(which, str(end.get("result") or "; ".join(map(str, end.get("errors") or [])) or end.get("subtype") or ""))
        if end.get("stop_reason") == "refusal":
            raise Trouble("Claude declined to answer")
        used, out = end.get("usage") or {}, end.get("structured_output")
        return (json.dumps(out) if out is not None else str(end.get("result") or ""), next((e.get("model") or "" for e in events if e.get("subtype") == "init"), ""),
                sum(used.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")), used.get("output_tokens") or 0)
    odd = next(filter(None, map(forbidden, events)), None)
    if odd:
        raise Trouble(f"Codex tried to {odd}, which it may not do here. Nothing of its answer was used.", True)
    end = next((e for e in reversed(events) if e.get("type") in ("turn.completed", "turn.failed")), None)
    if not end:
        raise silent()
    if end["type"] == "turn.failed":
        raise trouble(which, str((end.get("error") or {}).get("message") or ""))
    used = end.get("usage") or {}
    said = [i.get("text") or "" for e in events if e.get("type") == "item.completed" and (i := e.get("item") or {}).get("type") == "agent_message"]
    return (said or [""])[-1], model, used.get("input_tokens") or 0, used.get("output_tokens") or 0
