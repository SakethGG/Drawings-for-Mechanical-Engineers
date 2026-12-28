#!/usr/bin/env python3
"""Stands in for Claude Code: the same command line and the same output, and it talks to the real tool server. What it does is in the message:
lines `CALL tool {json}`, `SAY text`, `SLEEP seconds` and `FAIL text`. It writes what it was given into seen.json."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

args, put = sys.argv[1:], lambda **e: print(json.dumps(e), flush=True)
if args[:2] == ["auth", "status"]:
    print(json.dumps(dict(loggedIn=os.environ.get("FAKE_SIGNED_IN") != "no", authMethod="claude.ai", email="somebody@example.com")))
    sys.exit()
text = sys.stdin.read()
new = text.rpartition("\n\n")[2]                         # the message itself. What stands above it was said before
Path("seen.json").write_text(json.dumps(dict(args=args, text=text, env=sorted(k for k in os.environ if k.startswith("CLAUDE")))))
resumed = args[args.index("--resume") + 1] if "--resume" in args else ""
if resumed and "LOST" in new and "conversation so far" not in text:
    sys.exit(print("No conversation found with session ID: " + resumed, file=sys.stderr) or 1)
if "OLD" in new:
    sys.exit(print("error: unknown option '--permission-prompts'", file=sys.stderr) or 1)
put(type="system", subtype="init", session_id=resumed or "s1", mcp_servers=[dict(name="mechdraw", status="failed" if "BLIND" in new else "connected")])
srv = json.loads(Path(args[args.index("--mcp-config") + 1]).read_text())["mcpServers"]["mechdraw"]
p = subprocess.Popen([srv["command"], *srv["args"]], env={**os.environ, **srv["env"]}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


def ask(method, **params):
    p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)) + "\n")
    p.stdin.flush()
    return json.loads(p.stdout.readline())["result"]


ask("initialize", protocolVersion="2025-06-18")
assert len(ask("tools/list")["tools"]) == 7
bad, answers = "", []
for line in new.splitlines():
    what, _, rest = line.partition(" ")
    if what == "CALL":
        tool, _, given = rest.partition(" ")
        given = json.loads(given or "{}")
        put(type="assistant", message=dict(content=[dict(type="tool_use", name="mcp__mechdraw__" + tool, input=given)]))
        r = ask("tools/call", name=tool, arguments=given)
        answers.append(dict(error=r["isError"], text=" ".join(c.get("text", "PICTURE") for c in r["content"])))
        Path("answers.json").write_text(json.dumps(answers))
        put(type="user", message=dict(content=[dict(type="tool_result", content=r["content"])]))
    elif what == "SAY":
        put(type="stream_event", event=dict(type="content_block_start", content_block=dict(type="text")))
        for w in rest.split():
            put(type="stream_event", event=dict(type="content_block_delta", delta=dict(type="text_delta", text=w + " ")))
        put(type="assistant", message=dict(content=[dict(type="text", text=rest)]))
    elif what == "SLEEP":
        time.sleep(float(rest))
    elif what == "FAIL":
        bad = rest
p.stdin.close()
p.wait(10)
put(type="result", is_error=bool(bad), result=bad, session_id=resumed or "s1")
