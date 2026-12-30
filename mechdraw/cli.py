"""Command line: inspect, draw, check, look, rebuild, try, brief, suggest, approve, review, serve."""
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


def _brief(a):
    from . import approval
    d = approval.brief(a.out, a.part)
    if a.part:
        d["choices"] = approval.choices(approval.manifest(a.out))
    print(json.dumps(d, indent=1, ensure_ascii=False))
    return 0


def _suggest(a):
    from . import approval
    raw = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8").read()
    review, bad = approval.suggest(a.out, json.loads(raw), a.by)
    print(approval.table(review))
    if bad:
        print("\nLeft out, because it does not fit the part:\n  " + "\n  ".join(bad))
    print("\nNothing of this is on a drawing yet. The person decides, on the web page or with: python -m mechdraw approve OUT ID ...")
    return 1 if bad else 0


def _options(a):
    """The options file of a set, and what it says. Without one: the options that the set was drawn with."""
    from pathlib import Path
    from . import approval
    f = Path(a.config) if a.config else Path(a.out) / "options.json"
    return f, json.loads(f.read_text(encoding="utf-8")) if f.is_file() else approval.manifest(a.out)["options"]


def _approve(a):
    from . import approval
    review = approval.load(a.out)
    if not (a.accept or a.reject or a.answer):
        print(approval.table(review))
        return 0
    f, options = _options(a)
    say = {}
    for q in a.accept:
        i, _, value = q.partition("=")
        say |= {t["id"]: dict(state="accepted") for t in review["items"] if t["state"] == "proposed" and not t.get("stale")} if i == "all" else \
            {i: dict(state="accepted", **({"value": value} if value else {}))}
    say |= {i: dict(state="rejected") for i in a.reject}
    for q in a.answer:
        i, _, text = q.partition("=")
        say[i] = dict(answer=text)
    review = approval.decide(a.out, say)
    f.write_text(json.dumps(approval.apply(review, options), indent=2, ensure_ascii=False), encoding="utf-8")
    print(approval.table(review))
    print(f"\nWritten to {f}. Draw again to print it: python -m mechdraw draw FILE.step -o OUT -c {f}")
    return 0


def _rebuild(a):
    """Exit code 0: every sheet that was asked for gave the same part again."""
    from . import rebuild
    from .children import end_children_with_me
    end_children_with_me()
    say = lambda f, m: print(f"{f * 100:5.0f}%  {m}", file=sys.stderr, flush=True)
    rows = [s for s in rebuild.manifest(a.out)["sheets"] if s.get("part") and (not a.part or s["part"] in a.part)]
    if a.hand_out:
        for d in rebuild.hand_out(a.out, a.hand_out, a.part):
            print(d / "TASK.md")
        print(f"\nGive each of these tasks to a reader who does not know the part. Then: python -m mechdraw rebuild {a.step} -o {a.out} --hand-in {a.hand_out}")
        return 0
    problems = {}
    if a.hand_in:
        rebuild.hand_in(a.step, a.out, a.hand_in, a.by, a.part, say)
    elif not a.show:
        from .ai.providers import AIError, connect
        from .ai.rebuilder import Rebuild
        try:
            ai = connect(a.provider, a.model, base_url=a.base_url)
            if not (ai.model or ai.automatic):
                print("Choose one with --model:\n  " + "\n  ".join(ai.models()))
                return 2
            _, problems = Rebuild(ai, a.step, a.out, a.part, say).run()
        except AIError as e:
            raise ValueError(str(e)) from None
        print(f"{ai.calls} requests, {ai.input_tokens} tokens in, {ai.output_tokens} tokens out.")
    say(1, "Done")
    have = {p: r for p, r in rebuild.load(a.out).items() if any(s["part"] == p for s in rows)}
    print(rebuild.table(have, rows))
    for n, e in problems.items():
        print(f"error: No answer about {n}: {e}", file=sys.stderr)
    return 0 if len(have) == len(rows) and all(r["state"] == "passed" and r["valid"] for r in have.values()) else 1


def _try(a):
    from . import rebuild
    from .children import end_children_with_me
    end_children_with_me()
    r = rebuild.try_folder(a.folder)
    if not r["ok"]:
        print("Your steps cannot be built:\n" + r["why"])
        return 1
    print(f"Built: {' x '.join(map(str, r['size']))} {r['units']}, volume {r['volume']:,} {r['units']}³. Compare the picture with the sheet, view by view:\n{a.folder.rstrip('/')}/mine.png")
    return 0


def _review(a):
    from pathlib import Path
    from . import approval
    from .ai.agents import Review
    from .ai.providers import AIError, connect
    from .children import end_children_with_me
    end_children_with_me()
    say = lambda f, m: print(f"{f * 100:5.0f}%  {m}", file=sys.stderr, flush=True)
    try:
        ai = connect(a.provider, a.model, base_url=a.base_url)
        if not (ai.model or ai.automatic):
            print("Choose one with --model:\n  " + "\n  ".join(ai.models()))
            return 2
        if not (Path(a.out) / "manifest.json").is_file():
            from .pipeline import generate
            opts = json.loads(open(a.config, encoding="utf-8").read()) if a.config else {}
            generate(a.step, a.out, opts, a.name, lambda f, m: say(0, m))
        f, options = _options(a)
        if not f.is_file():
            f.write_text(json.dumps(options, indent=2, ensure_ascii=False), encoding="utf-8")
        review = Review(ai, a.step, a.out, f, a.name, a.note, a.part, say).run()
    except AIError as e:
        raise ValueError(str(e)) from None
    say(1, "Done")
    print(approval.table(review))
    if review["problems"]:
        print("\nLeft out:\n  " + "\n  ".join(review["problems"]))
    if review["left"]:
        print(f"\nIt stopped early. {review['stopped']}\nParts that are left: {', '.join(review['left'])}. To go on, add this to the same command: " + " ".join(f"--part {p}" for p in review["left"]))
    u = review["usage"]
    print(f"\n{u['requests']} requests, {u['input_tokens']} tokens in, {u['output_tokens']} tokens out."
          + ("" if u["pictures"] else " This model takes no pictures, so it worked from the feature lists alone.")
          + "\nNo tolerance is on a drawing yet. Accept what you want: python -m mechdraw approve OUT T1 T2 ...")
    return 0


def _report(man, out):
    s = man["summary"]
    print(f"{s['sheets']} sheets in {out}: {s['errors']} errors, {s['warnings']} warnings")
    for f in man["qa"]:
        print(f"  {f['level']:7} {f['sheet']:10} {f['rule']}: {f['message']}")
    return 1 if s["errors"] else 0


def _edit(a):
    from pathlib import Path
    from . import edit
    if not a.changes and not a.config:
        for k, c in edit.load(a.out)["sheets"].items():
            print(f"{k}: {len(c.get('changes') or {})} changed, {len(c.get('added') or [])} added")
            for i, v in (c.get("changes") or {}).items():
                print(f"  {i}: {json.dumps(v, ensure_ascii=False)}")
            for v in c.get("added") or []:
                print(f"  new: {json.dumps(v, ensure_ascii=False)}")
        return 0
    from .pipeline import rewrite
    if not (Path(a.out) / "manifest.json").is_file():
        raise ValueError(f"No finished drawing set in {a.out}. Draw it first")
    read = lambda f: json.loads(Path(f).read_text(encoding="utf-8"))
    opts = read(a.config) if a.config else read(Path(a.out) / "manifest.json")["options"]
    man = rewrite(a.out, opts, read(a.changes) if a.changes else None, lambda f, m: print(f"{f * 100:5.0f}%  {m}", file=sys.stderr))
    return _report(man, a.out)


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
    p.add_argument("--keep", action="store_true", help="with --only: put the new sheets into the finished set in the output folder and leave all others as they are")
    p.add_argument("--name", default="", help="assembly title")
    p = sub.add_parser("check", help="print the check results of a finished set; exit code 1 on errors")
    p.add_argument("out")
    p = sub.add_parser("look", help="save a picture of one sheet, or of one zone of it, for review")
    p.add_argument("out")
    p.add_argument("sheet", help="page number, drawing number or part id")
    p.add_argument("--zone", default="", help="zoom to a zone of the border grid: C4 or B2-D5")
    p.add_argument("--to", default="", help="PNG file to write (default: OUT/look/)")
    p = sub.add_parser("edit", help="show what a person has changed by hand in a finished set, or write the set again with a list of changes (see docs/EDITING.md)")
    p.add_argument("out")
    p.add_argument("--changes", metavar="FILE", help="edits.json with the changes that the set shall have from now on")
    p.add_argument("-c", "--config", help="options file, when texts in the title blocks have changed")
    p = sub.add_parser("rebuild", help="prove the detail sheets: a reader who sees only a sheet builds the part again, and the result is compared with the model (see docs/REBUILD.md)")
    p.add_argument("step")
    p.add_argument("-o", "--out", required=True, help="folder with the drawings")
    p.add_argument("--part", action="append", default=[], metavar="PART_ID", help="only this part. Can be repeated")
    p.add_argument("--provider", default="claude", help="who reads: claude-code or codex with your plan, or claude, openai, gemini, ollama or other with a key, as for review")
    p.add_argument("--model", default="", help="name of the model. It has to be able to read pictures")
    p.add_argument("--base-url", default="", help="address of the service, for ollama and other")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--hand-out", metavar="DIR", help="ask no model, but write one folder for each part with all that a reader may see: for an agent in a terminal, or a person")
    g.add_argument("--hand-in", metavar="DIR", help="compare the recipe.json files in these folders with the model")
    g.add_argument("--show", action="store_true", help="only show the results that are there")
    p.add_argument("--by", default="", help="who read the sheets, for --hand-in")
    p = sub.add_parser("try", help="for the reader: build the recipe.json in a folder and draw it as mine.png. Says nothing about the real part")
    p.add_argument("folder")
    p = sub.add_parser("brief", help="print what an AI model needs to know to choose views and tolerances: JSON about a finished set, or about one part")
    p.add_argument("out")
    p.add_argument("part", nargs="?", default="", help="part id, drawing number or page")
    p = sub.add_parser("suggest", help="file suggested views, tolerances and questions for approval (see docs/AI_REVIEW.md). Prints nothing on a sheet")
    p.add_argument("out")
    p.add_argument("file", help="JSON file, or - for standard input")
    p.add_argument("--by", default="", help="who suggests it")
    p = sub.add_parser("approve", help="show the suggestions, or write the ones that the person accepts into the options file")
    p.add_argument("out")
    p.add_argument("accept", nargs="*", metavar="ID", help="T1 T4=k5 V2, or all. Only what the person has said yes to")
    p.add_argument("--reject", nargs="+", default=[], metavar="ID")
    p.add_argument("--answer", action="append", default=[], metavar="ID=TEXT", help="answer a question, e.g. --answer Q3=\"STEEL C45\"")
    p.add_argument("-c", "--config", help="options file to change (default: OUT/options.json)")
    p = sub.add_parser("review", help="let an AI model look at a set and suggest views and tolerances (see docs/AI_REVIEW.md)")
    p.add_argument("step")
    p.add_argument("-o", "--out", required=True, help="folder with the drawings. They are made first when it is empty")
    p.add_argument("-c", "--config", help="options file. New views are written into it (default: OUT/options.json)")
    p.add_argument("--provider", default="claude", help="claude-code or codex: the program on this computer, signed in with your Claude or ChatGPT plan, without a key. Or a service with the key in the environment: "
                                                         "claude (ANTHROPIC_API_KEY), openai (OPENAI_API_KEY), gemini (GEMINI_API_KEY), ollama (no key), other (MECHDRAW_AI_KEY)")
    p.add_argument("--model", default="", help="name of the model. Without it, claude, claude-code and codex use their default and the others list what there is")
    p.add_argument("--base-url", default="", help="address of the service, for ollama and other")
    p.add_argument("--note", default="", help="what the model should know: load, speed, how the parts are made")
    p.add_argument("--part", action="append", default=[], metavar="PART_ID", help="review only this part. Can be repeated")
    p.add_argument("--name", default="", help="assembly title")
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
        if (Path(a.out) / "rebuild.json").is_file():
            from . import rebuild
            print("## Rebuilt from the sheets\n\n" + rebuild.table(rebuild.load(a.out)) + "\n")
        return 1 if man["summary"]["errors"] else 0
    if a.cmd == "look":
        from .review import look
        try:
            print(look(a.out, a.sheet, a.zone, a.to))
            return 0
        except (ValueError, OSError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    own = {"brief": _brief, "suggest": _suggest, "approve": _approve, "review": _review, "rebuild": _rebuild, "try": _try, "edit": _edit}
    if a.cmd in own:
        try:
            return own[a.cmd](a)
        except (ValueError, OSError, RuntimeError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    from .children import end_children_with_me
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
        if a.keep and not a.only:
            raise ValueError("--keep needs --only: which sheets shall be drawn again?")
        man = generate(a.step, a.out, opts, a.name, lambda f, m: print(f"{f * 100:5.0f}%  {m}", file=sys.stderr), only=a.only, keep=a.keep)
    except (LoadError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return _report(man, a.out)


if __name__ == "__main__":
    sys.exit(main())
