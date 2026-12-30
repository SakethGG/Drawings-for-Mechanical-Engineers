"""What the assistant can do in the chat panel: look at one set of drawings, try a plan in a scratch folder, file suggestions and propose changes.

`python -m mechdraw.web.tools JOB NAME` answers on stdin and stdout with the Model Context Protocol (JSON-RPC, one message per line). NAME is who uses it, Claude or
Codex. web/assistant.py gives them these tools and no others, so they can neither run commands nor open files. Nothing here changes the set: a proposed change is a
file in JOB/chat, which the page shows as a card. It is carried out when the person clicks on it: see `decide_change` in web/app.py.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

from .. import __version__, approval, children, edit
from ..files import put_in_place
from ..standards import Options, parse_scale, usable_scales

ROOT = Path(__file__).resolve().parents[2]
CHAT = "chat"                                            # the folder of the conversation in a job
MOST = 60_000                                            # characters of one answer
LEAN = 24_000                                            # the overview of a large set says less about each part, because every answer counts towards the plan of the person
SIGNED = ("approved_by", "checked_by")                   # a person puts a name there, by hand
APPROVED = ("general_tolerance",)
GUIDES = {"views": "PLAN_OVERRIDES.md", "options": "OPTIONS.md", "drafting rules": "DRAFTING_RULES.md", "checking a sheet": "REVIEW_CHECKLIST.md", "tolerances": "SKILL.md",
          "editing by hand": "EDITING.md", "rebuild test": "REBUILD.md"}


# ------------------------------------------------------------------ changes
class Already(ValueError):
    """The options hold this change."""


def merged(options, change, man):
    """The options with a change: {"options": {name: value}, "parts": {id: {"material": …, "plan": {…}}}}. null takes a setting away, so that it is automatic again.
    Refuses what only the person can give: tolerances, and names that stand for a signature."""
    if not isinstance(change, dict) or set(change) - {"options", "parts"} or any(not isinstance(v, dict) for v in change.values()):
        raise ValueError('A change looks like {"options": {"sheet": "A2"}, "parts": {"P003": {"plan": {"views": ["top"]}}}}')
    out, known = copy.deepcopy(options), {p["id"] for p in man["parts"]}
    for k, v in (change.get("options") or {}).items():
        if k in APPROVED:
            raise ValueError("A general tolerance is suggested with the tool suggest, and the person accepts it in the tab AI review")
        if k in SIGNED:
            raise ValueError(f"{k} stands for a person who has looked at the drawings. The person enters it")
        if k == "parts":
            raise ValueError('Parts belong into "parts", next to "options"')
        out.pop(k, None) if v is None else out.__setitem__(k, v)
    parts = out.setdefault("parts", {})
    for pid, p in (change.get("parts") or {}).items():
        if pid not in known:
            raise ValueError(f"There is no part {pid!r}. There are {', '.join(sorted(known))}")
        if not isinstance(p, dict):
            raise ValueError(f"parts.{pid} must be an object")
        if "tolerances" in p:
            raise ValueError("Tolerances are suggested with the tool suggest, and the person accepts them in the tab AI review")
        own = dict(parts.get(pid) or {})
        for k, v in p.items():
            if k == "plan" and isinstance(v, dict):
                v = {q: w for q, w in ((own.get("plan") or {}) | v).items() if w is not None} or None
            own.pop(k, None) if v is None else own.__setitem__(k, v)
        parts[pid] = own
    out = Options.from_dict(out).to_dict()
    if out == Options.from_dict(options).to_dict():
        raise Already("The set is drawn like this already")
    return out


def described(before, after, man):
    """What is different, in words made from the values themselves and not by the model that proposed them."""
    before, after = Options.from_dict(before).to_dict(), Options.from_dict(after).to_dict()
    show = lambda v: "empty" if v in ("", None, []) else {True: "yes", False: "no"}[v] if isinstance(v, bool) else "; ".join(map(str, v)) if isinstance(v, list) else str(v)
    lines = [f"{k.replace('_', ' ')}: {show(before[k])} → {show(v)}" for k, v in after.items() if k != "parts" and v != before[k]]
    rows = {p["id"]: p for p in man["parts"]}
    for pid in after["parts"]:
        a, b, row = before["parts"].get(pid) or {}, after["parts"][pid] or {}, rows.get(pid) or {}
        old, new = a.get("plan") or {}, b.get("plan") or {}
        what = [f"{k}: {show(a.get(k) or row.get(k))} → {b.get(k) or 'automatic again'}" for k in ("name", "material", "finish", "kind") if (a.get(k) or "") != (b.get(k) or "")]
        if new != old:
            what += approval._describe_plan(old, new)
            if new.get("notes") != old.get("notes"):
                what += [f"note: {q if isinstance(q, str) else q['text']}" for q in new.get("notes") or []]
        lines += [f"{row.get('name', pid)}: {t}" for t in what]
    return lines


def only_plan_of(change):
    """The part, when a change is a new plan of one part and nothing else. Then one sheet is drawn and not the whole set."""
    parts = change.get("parts") or {}
    one = next(iter(parts), "")
    return one if len(parts) == 1 and set(parts[one]) == {"plan"} and not change.get("options") else ""


# -------------------------------------------------------------------- tools
class Tools:
    def __init__(self, job, by="AI"):
        self.job, self.by = Path(job).resolve(), by
        self.out, self.chat, self.drawing = self.job / "out", self.job / CHAT, None

    def man(self):
        try:
            return approval.manifest(self.out)
        except (OSError, ValueError):
            raise ValueError("There is no finished set at the moment. The person may be drawing it again")

    def row(self, man, part):
        row = next((s for s in man["sheets"] if s.get("part") and part in (s["part"], s["number"], str(s["page"]))), None)
        if not row:
            raise ValueError(f"No detail sheet for {part!r}. There are {', '.join(s['part'] for s in man['sheets'] if s.get('part')) or 'none'}")
        return row

    def overview(self):
        man = self.man()
        d, usual = lean(approval.brief(self.out)), Options().to_dict()
        d["options that are not the usual ones"] = {k: v for k, v in man["options"].items() if v != usual.get(k)}
        d["changed by hand on these sheets"] = [k for k, c in edit.load(self.out)["sheets"].items() if c.get("changes") or c.get("added")]
        r = approval.load(self.out)
        d["suggestions in the tab AI review"] = [{k: i.get(k) for k in ("id", "part", "text", "label", "state")} for i in r["items"]]
        d["questions in the tab AI review"] = [{k: q.get(k) for k in ("id", "part", "question", "answer")} for q in r["questions"]]
        return [told(d, "suggestions in the tab AI review", "sheets", "findings")]

    def part(self, part):
        man = self.man()
        return [told(approval.brief(self.out, self.row(man, part)["part"]), "features")]

    def look(self, sheet="", zone="", trial=False):
        from ..review import look
        man, folder = self.man(), self.out
        if trial:
            folder = self.chat / "try"
            if not (self.chat / "try.json").is_file():
                raise ValueError("Nothing has been tried yet")
            man = approval.manifest(folder)
            sheet = man["sheets"][0]["page"]
        elif not sheet:
            raise ValueError("Say which sheet")
        f = look(folder, sheet, zone, self.chat / "look.png", 1600)
        row = next(s for s in man["sheets"] if str(sheet) in (str(s["page"]), s["number"], s.get("part")))
        return [picture(f), told(dict(findings_on_this_sheet=[dict(level=q["level"], rule=q["rule"], message=q["message"]) for q in man["qa"] if q["page"] == row["page"]]))]

    def guide(self, about):
        if about not in GUIDES:
            raise ValueError(f"There is a guide about {', '.join(GUIDES)}")
        f = GUIDES[about]
        if f == "SKILL.md":
            t = (ROOT / ".claude" / "skills" / "cad-drawings" / f).read_text(encoding="utf-8")
            t = "In this chat the tool `suggest` takes the place of the command, and `part` that of `brief`. Views go through `propose`.\n\n" + t[t.index("## Review for approval"):]
        else:
            t = (ROOT / "docs" / f).read_text(encoding="utf-8")
        return [dict(type="text", text=t)]

    def try_change(self, part, change):
        from ..ai.agents import _state
        man = self.man()
        row = self.row(man, part)
        pid, page = row["part"], row["page"]
        options = merged(man["options"], change, man)
        folder = self.chat / "try"
        shutil.rmtree(folder, ignore_errors=True)
        (self.chat / "try.json").unlink(missing_ok=True)
        folder.mkdir(parents=True, exist_ok=True)
        if (self.out / edit.FILE).is_file():             # what the person changed by hand is on the new sheet too
            shutil.copyfile(self.out / edit.FILE, folder / edit.FILE)
        f = self.chat / "try.options.json"
        f.write_text(json.dumps(options), encoding="utf-8")
        name = json.loads((self.job / "job.json").read_text(encoding="utf-8")).get("name") or man["name"]
        self.drawing = children.hold(subprocess.Popen([sys.executable, "-m", "mechdraw", "draw", str(self.job / "input.step"), "-o", str(folder), "-c", str(f), "--name", name, "--only", pid], cwd=ROOT,
                                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", **children.apart()))
        err = self.drawing.communicate()[1]
        if self.drawing.returncode not in (0, 1) or not (folder / "manifest.json").is_file():
            raise ValueError("It could not be drawn: " + (err.strip().splitlines() or ["no reason given"])[-1].removeprefix("error: "))
        from ..review import look
        new = next(s for s in approval.manifest(folder)["sheets"] if s.get("part") == pid)
        png = look(folder, new["page"], "", self.chat / "try.png", 1600)
        (was, _), (now, messages) = _state(self.out, page), _state(folder, new["page"])
        (self.chat / "try.json").write_text(json.dumps(dict(part=pid, options=options)), encoding="utf-8")
        facts = dict(tried="in a scratch folder. The person does not see it yet: use propose if it is better", errors=dict(before=was[0], now=now[0]),
                     features_without_a_size=dict(before=was[1], now=now[1]), without_size=new["no_size"], findings=messages, views=new["views"], sheet_size=new["size"], scale=new["scale"], plan=new["plan"])
        scale = parse_scale(new["scale"])
        if scale and not any(abs(scale - s) < 1e-6 for s in usable_scales(options["standard"])):
            facts["about the scale"] = "ISO 5455 does not recommend it. Take 1, 2, 5, 10, 20 or 50 to 1, or 1 to one of these, unless the person has asked for this one"
        return [told(facts), picture(png)]

    def suggest(self, suggestions):
        if isinstance(suggestions, dict) and any(isinstance(p, dict) and ("plan" in p or "plan_reason" in p) for p in (suggestions.get("parts") or {}).values()):
            raise ValueError("Views and other parts of a plan go through the tool propose")
        self.man()
        before = {i["id"] for i in approval.load(self.out)["items"]}
        review, bad = approval.suggest(self.out, suggestions, self.by)
        new = [{k: i.get(k) for k in ("id", "part", "text", "label", "effect")} for i in review["items"] if i["id"] not in before]
        return [told({"filed": new, "open questions": [q["question"] for q in review["questions"] if q["state"] == "open"], "refused, correct these and send them again": bad,
                      "next": "They wait in the tab AI review, where the person accepts, changes or rejects each one"})]

    def propose(self, title, reason, change):
        man = self.man()
        after = json.loads(json.dumps(merged(man["options"], change, man)))
        planned = [pid for pid, p in (change.get("parts") or {}).items() if "plan" in p]
        if len(planned) > 1:
            raise ValueError("Make one card for the plan of each part, so that the person can decide about each sheet")
        tried = json.loads((self.chat / "try.json").read_text(encoding="utf-8")) if (self.chat / "try.json").is_file() else {}
        seen = tried.get("options") == after
        if planned and not (seen and tried["part"] == planned[0]):      # a plan can fail, and the page has no form to take it back
            raise ValueError("Try exactly this change with try_change first, for the part whose plan it is, and look at the picture")
        title, reason = " ".join(str(title).split())[:120], " ".join(str(reason).split())[:600]
        if not title or not reason:
            raise ValueError("A change needs a title and a reason")
        n = 1 + max((int(f.stem[1:]) for f in self.chat.glob("C[0-9]*.json")), default=0)                           # for Windows, chat.json begins with a C too
        card = dict(id=f"C{n}", title=title, reason=reason, change=change, lines=described(man["options"], after, man), part=only_plan_of(change), state="open", picture=False)
        if seen:
            shutil.copyfile(self.chat / "try.png", self.chat / f"C{n}.png")
            card["picture"] = True
        f = self.chat / f"C{n}.json"
        f.with_suffix(".tmp").write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
        put_in_place(f.with_suffix(".tmp"), f)
        return [dict(type="text", text=f"The person sees this as card {card['id']}: {'; '.join(card['lines'])}. It is carried out only if they accept it. Do not say that it is done.")]

    def stop(self):
        p = self.drawing
        if p and p.poll() is None:
            children.end(p)


def lean(d):
    """The overview of a set, with less about each part and each finding the larger it is. `part` and `look` have the rest."""
    def findings():
        groups = {}
        for f in d["findings"]:
            g = groups.setdefault((f["level"], f["rule"]), dict(level=f["level"], rule=f["rule"], count=0, sheets=[], for_example=f["message"]))
            g["count"] += 1
            if f["sheet"] and f["sheet"] not in g["sheets"]:
                g["sheets"].append(f["sheet"])
        d["findings"] = list(groups.values())

    def neighbours():
        d["parts"] = [{k: v for k, v in p.items() if k != "next_to" and v not in ("", None)} for p in d["parts"]]

    def sheets():
        d["sheets"] = [s for s in d["sheets"] if not s.get("part")]

    def bought():
        d["parts that are bought, only their names"] = sorted({p["name"] for p in d["parts"] if "sheet" not in p})
        d["parts"] = [p for p in d["parts"] if "sheet" in p]
    for less in (findings, neighbours, sheets, bought):
        if len(json.dumps(d, ensure_ascii=False)) <= LEAN:
            break
        less()
    return d


def told(d, *spare):
    """A dict as text. What is too long loses these keys, the first one first."""
    d = dict(d)
    for k in (*spare, None):
        t = json.dumps(d, ensure_ascii=False)
        if len(t) <= MOST or k is None:
            break
        d[k] = f"left out here, {len(d.get(k) or ())} entries are too many. Ask for one part at a time"
    return dict(type="text", text=t if len(t) <= MOST else t[:MOST] + " … cut off here")


def picture(f):
    return dict(type="image", data=base64.b64encode(Path(f).read_bytes()).decode(), mimeType="image/png")


TEXT, OBJECT = {"type": "string"}, {"type": "object"}
TYPES = {"string": (str, "text"), "object": (dict, "an object"), "boolean": (bool, "true or false")}
CHANGE = '{"options": {"sheet": "A2"}, "parts": {"P003": {"material": "…", "plan": {"views": ["top", "right"], "scale": null}}}}. Only what changes. null: automatic again'
LIST = {
    "overview": ("The set: parts with id, quantity, size and material, all sheets, what the checker found, the options, what was changed by hand and what was suggested. Start here.", {}, []),
    "part": ("All about one part and its detail sheet: recognised features with ids, what each one touches, the plan of the sheet, positions, what has no size, and the findings.",
             {"part": {**TEXT, "description": "Part id such as P003"}}, ["part"]),
    "look": ("A picture of a sheet, or of some of its zones, and what the checker found there. Small text can only be read when you zoom in on a few zones.",
             {"sheet": {**TEXT, "description": "Page number, drawing number or part id. Not needed with trial"}, "zone": {**TEXT, "description": "One zone or a range, such as B2 or A1-C4. Leave it out for the whole sheet"},
              "trial": {"type": "boolean", "description": "true: the sheet from your last try_change instead of the one of the person"}}, []),
    "guide": ("The rules and formats of Mechdraw. Read 'views' before you change a plan, 'options' before you change options, and 'tolerances' before suggest.", {"about": {"type": "string", "enum": list(GUIDES)}}, ["about"]),
    "try_change": ("Draws the detail sheet of one part with a change, in a scratch folder, and shows you the result next to the counts of errors and missing sizes. The set of the person stays as it is. "
                   "Takes 10 seconds to a few minutes.", {"part": {**TEXT, "description": "The part whose sheet you want to see"}, "change": {**OBJECT, "description": CHANGE}}, ["part", "change"]),
    "suggest": ("Files suggestions for tolerances, fits, roughness and the general tolerance, and questions that only the person can answer. They wait in the tab AI review and are printed only after the person "
                "has accepted them.", {"suggestions": {**OBJECT, "description": "summary, general, parts and questions, as in the guide 'tolerances'"}}, ["suggestions"]),
    "propose": ("Shows the person a card with a change and the buttons to accept or reject it. For views, sections, scale, sheet size, names, materials and other options. A change with a plan has to be tried first, exactly like this, and one card holds the plan of one part.",
                {"title": {**TEXT, "description": "What it does, in a few words"}, "reason": {**TEXT, "description": "Why, in one or two plain sentences"},
                 "change": {**OBJECT, "description": CHANGE}}, ["title", "reason", "change"]),
}
READS = ("overview", "part", "look", "guide")


def listed():
    return [dict(name=n, description=text, inputSchema=dict(type="object", properties=props, required=need, additionalProperties=False), annotations=dict(readOnlyHint=n in READS, destructiveHint=False))
            for n, (text, props, need) in LIST.items()]


def call(tools, name, args):
    """The result of one tool. What goes wrong is told in words, so that the model can correct itself."""
    try:
        if name not in LIST:
            raise ValueError(f"There is no tool {name!r}")
        _, props, need = LIST[name]
        if not isinstance(args, dict) or set(args) - set(props) or set(need) - set(args):
            raise ValueError(f"{name} takes {', '.join(props) or 'nothing'}")
        args = dict(args)
        for k, v in args.items():
            kind, words = TYPES[props[k]["type"]]
            if kind is dict and isinstance(v, str):      # some models write an object as text, or a page as a number
                try:
                    v = json.loads(v)
                except ValueError:
                    pass
            elif kind is str and type(v) is int:
                v = str(v)
            if not isinstance(v, kind):
                raise ValueError(f"{k} must be {words}")
            args[k] = v
        return dict(content=getattr(tools, name)(**args), isError=False)
    except Exception as e:
        return dict(content=[dict(type="text", text=str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}")], isError=True)


def answer(tools, m):
    """The reply to one message, or None when it wants none."""
    if "id" not in m or "method" not in m:
        return None
    p, ok = m.get("params") or {}, lambda r: dict(jsonrpc="2.0", id=m["id"], result=r)
    if m["method"] == "initialize":
        return ok(dict(protocolVersion=p.get("protocolVersion", "2025-06-18"), capabilities=dict(tools={}), serverInfo=dict(name="mechdraw", version=__version__)))
    if m["method"] == "ping":
        return ok({})
    if m["method"] == "tools/list":
        return ok(dict(tools=listed()))
    if m["method"] == "tools/call":
        return ok(call(tools, p.get("name"), p.get("arguments") or {}))
    return dict(jsonrpc="2.0", id=m["id"], error=dict(code=-32601, message="Method not found"))


def main(job, by="AI"):
    reply, sys.stdout = sys.stdout, sys.stderr           # nothing else may print between the replies
    tools, todo = Tools(job, by), queue.Queue()
    tools.chat.mkdir(exist_ok=True)

    def leave(*_):                                       # the program has ended, or was stopped
        tools.stop()
        os._exit(0)
    signal.signal(signal.SIGTERM, leave)

    def listen():
        for line in sys.stdin:
            if line.strip():
                todo.put(line)
        leave()
    threading.Thread(target=listen, daemon=True).start()
    while True:
        try:
            m = json.loads(todo.get())
        except ValueError:
            continue
        r = answer(tools, m) if isinstance(m, dict) else None
        if r:
            reply.write(json.dumps(r) + "\n")
            reply.flush()


if __name__ == "__main__":
    main(*sys.argv[1:3])
