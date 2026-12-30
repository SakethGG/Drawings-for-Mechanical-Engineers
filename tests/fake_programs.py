"""Stands in for Claude Code and for Codex: the same command lines and the same output. The first argument says which one it plays.

A message of the chat says what to do: lines `CALL tool {json}`, `SAY text`, `SLEEP seconds`, `FAIL text` and `RUN command`. The tools are those of the real
tool server. A question of the review or the rebuild test is answered from its data, as in fake_ai.py. What the program was given goes into seen.json in the
folder of the chat, and for questions as a line into the file FAKE_LOG. FAKE_SIGNED_IN=no, FAKE_PLAN=no, FAKE_OLD, FAKE_RUN and FAKE_LIMIT=P002 (the plan is used
up when the question is about that part) make trouble.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import fake_ai

which, args, fake = sys.argv[1], sys.argv[2:], os.environ.get
SIGNED_IN, PLAN = fake("FAKE_SIGNED_IN") != "no", fake("FAKE_PLAN") != "no"
LIMIT = "You've hit your usage limit. Try again at 3 PM."


def put(**e):
    print(json.dumps(e), flush=True)


def leave(text, code=1):
    print(text, file=sys.stderr)
    sys.exit(code)


class Claude:
    old = "error: unknown option '--permission-prompts'", 1

    def __init__(self):
        after = lambda k: args[args.index(k) + 1] if k in args else ""
        self.text, self.pictures, self.model = sys.stdin.read(), 0, after("--model")
        self.schema, self.session, self.prompt = json.loads(after("--json-schema") or "null"), after("--resume"), Path(after("--system-prompt-file")).read_text(encoding="utf-8")
        if "--input-format" in args:
            content = json.loads(self.text)["message"]["content"]
            self.text, self.pictures = content[-1]["text"], sum(b["type"] == "image" for b in content)
        self.server = json.loads(Path(after("--mcp-config")).read_text(encoding="utf-8"))["mcpServers"]["mechdraw"] if "--mcp-config" in args else None

    def start(self, blind=False, lost=False):
        if lost:
            leave("No conversation found with session ID: " + self.session)
        put(type="system", subtype="init", session_id=self.session or "s1", model=self.model or "claude-test-1", mcp_servers=[dict(name="mechdraw", status="failed" if blind else "connected")])

    def tool(self, name, given):
        put(type="assistant", message=dict(content=[dict(type="tool_use", name="mcp__mechdraw__" + name, input=given)]))

    def answered(self, name, given, content):
        put(type="user", message=dict(content=[dict(type="tool_result", content=content)]))

    def say(self, text):
        put(type="stream_event", event=dict(type="content_block_start", content_block=dict(type="text")))
        for w in text.split():
            put(type="stream_event", event=dict(type="content_block_delta", delta=dict(type="text_delta", text=w + " ")))
        put(type="assistant", message=dict(content=[dict(type="text", text=text)]))

    def end(self, bad="", out=None):
        given = {} if out is None else dict(structured_output=out) if self.schema else dict(result=json.dumps(out))
        put(**dict(type="result", is_error=bool(bad), result=bad, session_id=self.session or "s1", stop_reason="end_turn", usage=dict(input_tokens=40, cache_read_input_tokens=60, output_tokens=10)) | given)


class Codex:
    old = "error: unexpected argument '--ignore-rules' found\n\nUsage: codex exec [OPTIONS] [PROMPT]", 2

    def __init__(self):
        p = argparse.ArgumentParser(prog="codex")
        for flag in ("--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check"):
            p.add_argument(flag, action="store_true")
        p.add_argument("-c", action="append", default=[])
        p.add_argument("-i", action="append", nargs="+", default=[])          # it takes all that follow, as the real one does
        p.add_argument("--output-schema")
        p.add_argument("words", nargs="*")
        a = p.parse_intermixed_args(args)
        assert a.words[0] == "exec" and a.words[-1] == "-" and a.json, a
        self.set = {k: tomllib.loads("x = " + v)["x"] for k, v in (c.split("=", 1) for c in a.c)}
        self.text, self.pictures, self.model = sys.stdin.read(), sum(Path(f).read_bytes()[:4] == b"\x89PNG" for q in a.i for f in q), self.set.get("model", "")
        self.schema, self.session = json.loads(Path(a.output_schema).read_text(encoding="utf-8")) if a.output_schema else None, a.words[2] if a.words[1] == "resume" else ""
        self.prompt, self.server = Path(self.set["model_instructions_file"]).read_text(encoding="utf-8"), self.set.get("mcp_servers.mechdraw")

    def start(self, blind=False, lost=False):
        if lost:
            leave(f"Error: thread/resume: thread/resume failed: no rollout found for thread id {self.session} (code -32600)")
        if blind:
            leave("Reading prompt from stdin...\nError: required MCP servers failed to initialize: mechdraw: handshaking with MCP server failed\nLocation: somewhere")
        put(type="thread.started", thread_id=self.session or "s1")
        put(type="turn.started")

    def item(self, how, **item):
        put(type=f"item.{how}", item=dict(id="item_1", **item))

    def tool(self, name, given):
        self.item("started", type="mcp_tool_call", server="mechdraw", tool=name, arguments=given, result=None, error=None, status="in_progress")

    def answered(self, name, given, content):
        self.item("completed", type="mcp_tool_call", server="mechdraw", tool=name, arguments=given, result=dict(content=content, structured_content=None), error=None, status="completed")

    def say(self, text):
        self.item("completed", type="agent_message", text=text)

    def end(self, bad="", out=None):
        if bad:
            put(type="error", message=bad)
            put(type="turn.failed", error=dict(message=json.dumps(dict(detail=bad))))
            sys.exit(1)
        if out is not None:
            self.say(json.dumps(out))
        put(type="turn.completed", usage=dict(input_tokens=100, cached_input_tokens=60, output_tokens=10))


def seen(p):
    return dict(which=which, args=args, text=p.text, pictures=p.pictures, model=p.model, prompt=p.prompt, schema=p.schema, env=sorted(k for k in os.environ if k.startswith(("CLAUDE", "CODEX", "ANTHROPIC", "OPENAI"))))


def question(p):
    """One question of the review or the rebuild test."""
    if fake("FAKE_LOG"):
        f = os.open(fake("FAKE_LOG"), os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        os.write(f, (json.dumps(seen(p) | dict(files=sorted(os.listdir()))) + "\n").encode())                 # in one piece, since several write at once
    if fake("FAKE_OLD") and p.schema:
        leave(*p.old)
    p.start()
    if fake("FAKE_RUN"):
        p.item("started", type="command_execution", command="ls", status="in_progress")
    data = json.JSONDecoder().raw_decode(p.text)[0] if p.text.startswith("{") else {}
    schema = p.schema or json.loads(re.search(r"and nothing else:\n(.*)", p.text)[1])
    if fake("FAKE_LIMIT") and (data.get("sheet") or {}).get("part", {}).get("id") == fake("FAKE_LIMIT"):
        return p.end(LIMIT)
    if "steps" in schema["properties"]:                  # FAKE_READINGS: a file with {word on the sheet, or nothing for all others: answer}
        words, answers = {w[0] for w in data["words on the sheet, with their place in mm from the bottom left corner"]}, json.loads(Path(fake("FAKE_READINGS")).read_text(encoding="utf-8"))
        return p.end(out=next((a for w, a in answers.items() if w in words), answers.get("")))
    p.end(out=fake_ai.answer(schema, data))


def chat(p):
    new = p.text.rpartition("\n\n")[2]                   # the message itself. What stands above it was said before
    Path("seen.json").write_text(json.dumps(seen(p)), encoding="utf-8")
    if "OLD" in new:
        leave(*p.old)
    p.start("BLIND" in new, bool(p.session) and "LOST" in new and "conversation so far" not in p.text)
    s = subprocess.Popen([p.server["command"], *p.server["args"]], env={**os.environ, **p.server["env"]}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")

    def ask(method, **params):
        s.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)) + "\n")
        s.stdin.flush()
        return json.loads(s.stdout.readline())["result"]
    ask("initialize", protocolVersion="2025-06-18")
    assert len(ask("tools/list")["tools"]) == 7
    bad, answers = "", []
    for line in new.splitlines():
        what, _, rest = line.partition(" ")
        if what == "CALL":
            tool, _, given = rest.partition(" ")
            given = json.loads(given or "{}")
            p.tool(tool, given)
            r = ask("tools/call", name=tool, arguments=given)
            answers.append(dict(error=r["isError"], text=" ".join(c.get("text", "PICTURE") for c in r["content"])))
            Path("answers.json").write_text(json.dumps(answers), encoding="utf-8")
            p.answered(tool, given, r["content"])
        elif what == "SAY":
            p.say(rest)
        elif what == "RUN":
            p.item("started", type="command_execution", command=rest, status="in_progress")
        elif what == "SLEEP":
            time.sleep(float(rest))
        elif what == "FAIL":
            bad = rest
    s.stdin.close()
    s.wait(10)
    p.end(bad)


if args == ["auth", "status"] and which == "claude":
    print(json.dumps(dict(loggedIn=SIGNED_IN, authMethod="claude.ai" if PLAN else "api_key", email="somebody@example.com")))
elif args == ["login", "status"] and which == "codex":
    leave("Not logged in" if not SIGNED_IN else "Logged in using ChatGPT" if PLAN else "Logged in using an API key - sk-***abc", not SIGNED_IN)
elif args == ["debug", "models"] and which == "codex":
    print(json.dumps(dict(models=[dict(slug="gpt-b", display_name="GPT B", priority=9, visibility="list"), dict(slug="gpt-a", display_name="GPT A", priority=1, visibility="list"),
                                  dict(slug="gpt-inside", display_name="Inside", priority=0, visibility="hide")])))
else:
    program = (Claude if which == "claude" else Codex)()
    (chat if program.server else question)(program)
