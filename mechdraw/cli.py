"""Command line: inspect, draw, check, look, serve."""
from __future__ import annotations

import argparse
import json
import sys
import time


def _browse(host, port):
    """Open the web page as soon as the server answers."""
    import socket
    import webbrowser
    for _ in range(600):
        try:
            socket.create_connection((host, port), 1).close()
            break
        except OSError:
            time.sleep(0.2)
    else:
        return
    url = f"http://{host}:{port}"
    print(f"\n  Mechdraw is running at {url}\n  Keep this window open while you work. Close it to stop Mechdraw.\n", flush=True)
    webbrowser.open(url)


def main(argv=None):
    for s in (sys.stdout, sys.stderr):              # Windows uses an old code page for pipes and files, without \u2300 or \u21a7
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="mechdraw", description="Turn a STEP assembly into a manufacturing drawing set.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inspect", help="list the parts in a STEP file as JSON")
    p.add_argument("step")
    p = sub.add_parser("draw", help="generate the drawing set")
    p.add_argument("step")
    p.add_argument("-o", "--out", required=True, help="output folder")
    p.add_argument("-c", "--config", help="JSON file with options (see docs/OPTIONS.md)")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override one option, e.g. --set sheet=A2")
    p.add_argument("--only", action="append", metavar="PART_ID", help="draw only these detail sheets, e.g. --only P003")
    p.add_argument("--name", default="", help="assembly title")
    p = sub.add_parser("check", help="print the check results of a finished set; exit code 1 on errors")
    p.add_argument("out")
    p = sub.add_parser("look", help="save a picture of one sheet, or of one zone of it, for review")
    p.add_argument("out")
    p.add_argument("sheet", help="page number, drawing number or part id")
    p.add_argument("--zone", default="", help="zoom to a zone of the border grid: C4 or B2-D5")
    p.add_argument("--to", default="", help="PNG file to write (default: OUT/look/)")
    p = sub.add_parser("serve", help="start the web interface")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--open", action="store_true", help="also open the page in the web browser")
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        import threading
        import uvicorn
        if a.open:
            threading.Thread(target=_browse, args=("127.0.0.1" if a.host == "0.0.0.0" else a.host, a.port), daemon=True).start()
        uvicorn.run("mechdraw.web.app:app", host=a.host, port=a.port, log_level="warning" if a.open else "info")
        return 0
    if a.cmd == "check":
        from pathlib import Path
        man = json.loads((Path(a.out) / "manifest.json").read_text(encoding="utf-8"))
        print((Path(a.out) / "qa_report.md").read_text(encoding="utf-8"))
        return 1 if man["summary"]["errors"] else 0
    if a.cmd == "look":
        from .review import look
        try:
            print(look(a.out, a.sheet, a.zone, a.to))
            return 0
        except (ValueError, OSError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    from .jobs import end_children_with_me
    from .loader import LoadError
    from .pipeline import generate, inspect
    end_children_with_me()
    try:
        if a.cmd == "inspect":
            print(json.dumps(inspect(a.step)[1], indent=2))
            return 0
        opts = json.loads(open(a.config, encoding="utf-8").read()) if a.config else {}
        for kv in a.set:
            k, _, v = kv.partition("=")
            try:
                opts[k] = json.loads(v)
            except json.JSONDecodeError:
                opts[k] = v
        man = generate(a.step, a.out, opts, a.name, lambda f, m: print(f"{f * 100:5.0f}%  {m}", file=sys.stderr), only=a.only)
    except (LoadError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    s = man["summary"]
    print(f"{s['sheets']} sheets in {a.out}: {s['errors']} errors, {s['warnings']} warnings")
    for f in man["qa"]:
        print(f"  {f['level']:7} {f['sheet']:10} {f['rule']}: {f['message']}")
    return 1 if s["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
