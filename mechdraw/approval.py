"""From suggestion to drawing: what an AI model finds is checked here, a person decides, and only then does it reach a sheet.

`brief()` tells an AI model everything the program knows about a set or a part, and what it can choose from.
`suggest()` checks what comes back and keeps it in `review.json` next to the drawings. Nothing is printed by that.
`decide()` records what the person accepts, changes or rejects, and `apply()` carries that into the options.

A model only ever picks from lists: a feature that exists, a class from a table, a datum that is on the sheet. The numbers are
worked out here. So a wrong suggestion can be a bad choice, but not an invented size.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

from .files import put_in_place
from .limits import BEARING_OUTSIDE, GENERAL_NAMES, IT, LETTERS, bearing
from .standards import PLAN_KEYS, Options
from .tolerances import GEOMETRIC, ROUGHNESS, TYPED, ZONES, check_entry, entry_text, parse_id, size_limits

FILE = "review.json"
TOPICS = ("material", "finish", "coating", "thread", "function", "fit", "surface", "marking", "manufacturing", "purchased part", "model", "other")
STATES = ("proposed", "accepted", "rejected")
SURE = ("high", "medium", "low")


# ------------------------------------------------------------- what an AI model gets to see
def manifest(out):
    f = Path(out) / "manifest.json"
    if not f.is_file():
        raise ValueError(f"No finished drawing set in {out}. Draw it first")
    man = json.loads(f.read_text(encoding="utf-8"))
    if outdated(man):
        raise ValueError("This set was drawn by an older version of Mechdraw, which did not save what a review needs. Draw it again first")
    return man


def outdated(man):
    """Whether a set comes from a version that did not save its features and tolerances yet. Its drawings can still be used."""
    return "general_tolerance" not in man["options"] or any(k not in s for s in man["sheets"] if s.get("part") for k in ("features", "tolerances", "no_size", "plan")) \
        or any(k not in p for p in man["parts"] for k in ("category", "size", "finish"))


def choices(man):
    """What may be chosen, so that no model has to guess it."""
    on = {}
    for name, (_, kinds, least, most, _) in GEOMETRIC.items():
        on[name] = dict(on=list(kinds), datums=f"{least}" if least == most else f"{least} to {most}")
    return dict(
        size=dict(on=["hole", "shaft", "slot", "length"],
                  value=f"an ISO 286 class: {', '.join(LETTERS)} with grade {min(IT)} to {max(IT)}. Capital letters for hole and slot (H7), small ones for shaft (k6). "
                        "A length also takes a class of ISO 2768 (f, m, c, v), which gives plus/minus"),
        geometric=dict(symbols=on, value=list(ZONES), unit="mm, the width of the zone"),
        roughness=dict(on=["hole", "shaft", "slot", "face"], value=list(ROUGHNESS), unit="Ra in micrometres"),
        general=dict(value={k: f"ISO 2768-{k}, {v}" for k, v in GENERAL_NAMES.items()}),
        question_topics=list(TOPICS), confidence=list(SURE))


def _neighbours(row):
    n = Counter()
    for f in row.get("features", []):
        for name in [f.get("fits", {}).get("name"), f.get("screw", {}).get("name"), *f.get("touches", [])]:
            if name:
                n[name] += 1
    return sorted(n)


def brief(out, part=""):
    """The facts about the whole set, or about one part with its features, as a dict for JSON."""
    man = manifest(out)
    o = man["options"]
    rows = {s["part"]: s for s in man["sheets"] if s.get("part")}
    if part:
        s = next((s for s in rows.values() if part in (s["part"], s["number"], str(s["page"]))), None)
        if s is None:
            raise ValueError(f"No detail sheet for {part!r}. There are {', '.join(rows) or 'none'}")
        p = next(p for p in man["parts"] if p["id"] == s["part"])
        return dict(
            part={k: p.get(k) for k in ("id", "name", "qty", "material", "finish", "size")}, assembly=man["name"], drawing_standard=o["standard"], units=o["units"],
            sheet=dict(page=s["page"], number=s["number"], size=s["size"], scale=s["scale"], views=s["views"], datums=sorted(set(s["datums"]))),
            frame="x points right, y up and z at the reader in the front view. All positions are in millimetres in this frame",
            plan=s["plan"], plan_overrides=(o["parts"].get(s["part"]) or {}).get("plan") or {}, features=s["features"], without_size=s["no_size"],
            approved_tolerances=s["tolerances"], general_tolerance=o["general_tolerance"],
            findings=[dict(level=f["level"], rule=f["rule"], message=f["message"]) for f in man["qa"] if f["page"] == s["page"]])
    return dict(
        assembly=man["name"], drawing_standard=o["standard"], units=o["units"], projection=o["projection"], general_tolerance=o["general_tolerance"],
        parts=[dict(**{k: p.get(k) for k in ("id", "item", "name", "qty", "kind", "category", "size", "material", "finish")},
                    **({"sheet": rows[p["id"]]["page"], "next_to": _neighbours(rows[p["id"]])} if p["id"] in rows else {})) for p in man["parts"]],
        sheets=[dict(page=s["page"], number=s["number"], title=s["title"], kind=s["kind"], part=s.get("part")) for s in man["sheets"]],
        findings=[dict(sheet=f["sheet"], level=f["level"], rule=f["rule"], message=f["message"]) for f in man["qa"]])


# ----------------------------------------------------------------- what a tolerance leads to
def plain(name):
    """A part name inside a sentence: "socket head cap screw ISO 4762 M8X25"."""
    return " ".join(w if any(c.isdigit() for c in w) or w in ("ISO", "DIN", "EN", "ASME", "ANSI", "JIS", "BS") else w.lower() for w in name.split())


def _mm(v):
    return f"{abs(v):.3f}".rstrip("0").rstrip(".")


def _play(least, most):
    """Play between a hole and a shaft in words. Negative play is interference."""
    if least >= -5e-6:
        return f"{_mm(least)} to {_mm(most)} mm of play"
    if most <= 5e-6:
        return f"{_mm(most)} to {_mm(least)} mm of interference, so it has to be pressed or shrunk together"
    return f"anything from {_mm(least)} mm of interference to {_mm(most)} mm of play"


def _loose(entry, axis, plan):
    """In words: the directions across the axis of a hole in which none of the datums of its position holds it."""
    held, flat, round_ = {axis}, plan.get("datums") or {}, plan.get("round_datums") or {}
    for L in entry.get("datums") or []:
        if L in flat:
            held.add(flat[L]["axis"])
        else:                                            # the axis of a bore, a boss or a turned part holds two directions
            held |= {*"xyz"} - {round_[L]["axis"] if L in round_ else "x"}
    out = []
    for k in sorted({*"xyz"} - held):
        L = next((L for L, q in sorted(flat.items()) if q["axis"] == k), None)
        out.append(f"No datum in this frame holds it along {k}, so the distance from an edge stays under the general tolerance there" + (f". Datum {L} would hold it." if L else "."))
    return " ".join(out)


def effect(entry, feature, sizes, plan=None):
    """What this choice means where the parts meet. sizes: {(part, diameter): (upper, lower, text)} of the other suggestions."""
    kind, ax, v, _ = parse_id(entry["feature"])
    if entry["type"] == "geometric" and entry["symbol"] == "position":
        out = [_loose(entry, "xyz"[ax], plan)] if plan and kind == "hole" else []
        if feature.get("screw"):
            free = v[0] - feature["screw"]["diameter"]
            out.insert(0, f"The {plain(feature['screw']['name'])} has {free:g} mm of room in this hole." +
                       (" The zone is wider than that: the screws may not go in." if entry["value"] > free + 1e-9 else ""))
        return " ".join(q for q in out if q)
    mate = feature.get("fits")
    if entry["type"] != "size" or kind not in ("hole", "shaft") or not mate:
        return ""
    up, lo, _ = size_limits(kind, v[0], entry["value"])
    if mate["bearing"]:
        other = bearing(mate["diameter"], bore=kind == "shaft") if mate["diameter"] <= BEARING_OUTSIDE[-1][0] else None
        with_ = f"{plain(mate['name'])} of normal class (ISO 492)"
    else:
        got = next((q for (p, d), q in sizes.items() if p == mate["part"] and abs(d - mate["diameter"]) < 6e-3), None)
        other, with_ = got and got[:2], got and f"{plain(mate['name'])} Ø{mate['diameter']:g} {got[2]}"
    if not other:
        return f"It goes together with {plain(mate['name'])} (Ø{mate['diameter']:g}), which has no tolerance here yet."
    mine, its = (v[0] + lo, v[0] + up), (mate["diameter"] + other[1], mate["diameter"] + other[0])
    hole, shaft = (mine, its) if kind == "hole" else (its, mine)
    return f"With {with_}: {_play(hole[0] - shaft[1], hole[1] - shaft[0])}."


def words(entry, units="mm"):
    """The choice as a person reads it: "k6 (+0.015/+0.002)", "run-out 0.02 to A", "Ra 0.8". The signs for the sheet need a font of their own."""
    if entry["type"] != "geometric":
        return entry_text(entry, units).lstrip("√")
    v = f"{entry['value'] / 25.4:.4f}".lstrip("0") if units == "in" else f"{entry['value']:g}"
    return f"{entry['symbol'].replace('_', ' ').replace('runout', 'run-out')} {v}" + (f" to {', '.join(entry['datums'])}" if entry.get("datums") else "")


def label(entry, f=None):
    """The feature in words, for the list that a person reads."""
    kind, ax, v, extra = parse_id(entry["feature"])
    if kind == "length":
        return f"Length {v[1] - v[0]:g} along {'xyz'[ax]}"
    if kind == "face":
        touch = (f or {}).get("touches")
        return f"Face at {'xyz'[ax]} = {v[0]:g}" + (f", on {', '.join(map(plain, touch))}" if touch else "") + (f", datum {f['datum']}" if f and f.get("datum") else "")
    n = (f or {}).get("count", 1)
    name = {"hole": "bore" if n == 1 else "holes", "shaft": "diameter", "slot": "slot" if n == 1 else "slots"}[kind]
    what = ((f or {}).get("fits") or {}).get("name") or ((f or {}).get("screw") or {}).get("name")
    text = f"{name} {'Ø' if kind != 'slot' else ''}{v[0]:g}" + (f", for {plain(what)}" if what else "")
    return f"{n} x {text}" if n > 1 else text[0].upper() + text[1:]


# ---------------------------------------------------------------------- the review file
def load(out):
    """review.json, or an empty review. What no longer fits the drawings is marked `stale`."""
    f = Path(out) / FILE
    r = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else dict(version=1, by="", made="", summary="", roles={}, items=[], views=[], questions=[], next=1)
    try:
        have = {s["part"]: {q.get("id") for q in s["features"]} for s in manifest(out)["sheets"] if s.get("part")}
    except (ValueError, KeyError):
        return r
    for i in r["items"]:
        i["stale"] = i["type"] != "general" and i["feature"] not in have.get(i["part"], ())
    return r


def save(out, review):
    f = Path(out) / FILE
    t = f.with_suffix(".tmp")
    t.write_text(json.dumps(review, indent=2, ensure_ascii=False), encoding="utf-8")
    put_in_place(t, f)


def _text(v, most, what, need=True):
    if not isinstance(v, str) or need and not v.strip():
        raise ValueError(f"{what} is missing" if need else f"{what} must be text")
    return " ".join(v.split())[:most]


def _sentence(v, what):
    v = _text(v, 400, what)
    return v if v[-1] in ".!?" else v + "."


def _entry(q):
    return {k: q[k] for k in ("feature", "type", "value", "symbol", "datums") if q.get(k) not in (None, "", [])}


def _key(e):
    return e["feature"], e["type"], e.get("symbol")


def check(q, row):
    """One suggested tolerance against the sheet of its part. Returns (entry, feature)."""
    if not isinstance(q, dict):
        raise ValueError("each tolerance must be an object")
    e = check_entry(_entry(q))
    f = next((f for f in row["features"] if f.get("id") == e["feature"]), None)
    if f is None:
        raise ValueError(f"{e['feature']}: this part has no such feature. There are {', '.join(f['id'] for f in row['features'] if f.get('id'))}")
    if e["type"] == "size" and TYPED.fullmatch(str(e["value"])):
        raise ValueError(f"{e['feature']}: suggest a class from the tables, not limits of your own")
    if e["type"] == "geometric":
        if e["value"] not in ZONES:
            raise ValueError(f"{e['feature']}: {e['symbol']} must be one of {', '.join(f'{z:g}' for z in ZONES)}")
        lost = [L for L in e.get("datums", []) if L not in row["datums"]]
        if lost:
            raise ValueError(f"{e['feature']}: datum {', '.join(lost)} is not on this sheet. There are {', '.join(sorted(set(row['datums']))) or 'none'}")
        if f.get("datum") in e.get("datums", []):
            raise ValueError(f"{e['feature']}: it is datum {f['datum']} itself and cannot refer to it")
    return e, f


def _describe_plan(old, new):
    """What a new plan changes, in words."""
    at = lambda q: f"Ø{q['diameter']:g}" if "diameter" in q else f"the face at {q.get('axis')} = {q.get('at', 0):g}"
    places = lambda v: ", ".join(f"{ax} = {', '.join(f'{q:g}' for q in qs)}" for ax, qs in v.items())
    texts = dict(
        front=lambda v: f"front view from {v} of the model", up=lambda v: f"{v} of the model points up", views=lambda v: "views: " + ", ".join(["front", *(q for q in v if q != "front")]),
        section=lambda v: f"section in the {v['view']} view" + (f" at {v['at']:g}" if "at" in v else "") if v and "view" in v else f"section across {v.get('axis')} at {v.get('at', 0):g}" if v else "no section",
        datums=lambda v: "datums: " + ", ".join(f"{L} on {at(q)}" for L, q in sorted(v.items())), origin=lambda v: "dimensions start at " + places({k: [q] for k, q in v.items()}),
        scale=lambda v: f"scale {v}", details=lambda v: "enlarged detail in the " + ", ".join(f"{q['view']} view" for q in v), notes=lambda v: f"{len(v)} note(s)",
        dims=lambda v: "dimension added at " + places(v), skip_dims=lambda v: "no dimension at " + places(v), auxiliary=lambda v: "auxiliary view" if v else "no auxiliary view")
    out = [texts[k](new[k]) for k in PLAN_KEYS if k in new and new[k] != old.get(k)]
    return out + [f"{k.replace('_', ' ')}: automatic again" for k in PLAN_KEYS if k in old and k not in new]


def _sizes(review, man):
    """(part, diameter) -> limits of everything that is suggested or approved, to work out fits between two made parts."""
    out, approved = {}, [(pid, e) for pid, p in man["options"]["parts"].items() for e in p.get("tolerances") or [] if e["type"] == "size"]
    for pid, e in approved + [(i["part"], i) for i in review["items"] if i["type"] == "size" and i["state"] != "rejected"]:
        kind, _, v, _ = parse_id(e["feature"])
        if kind in ("hole", "shaft"):
            up, lo, cls = size_limits(kind, v[0], e["value"])
            out[pid, v[0]] = up, lo, cls or str(e["value"])
    return out


def _refresh(review, man):
    """Texts and effects that follow from the choices."""
    rows, units, sizes = {s["part"]: s for s in man["sheets"] if s.get("part")}, man["options"]["units"], _sizes(review, man)
    for i in review["items"]:
        if i["type"] == "general":
            i["text"] = f"ISO 2768-{i['value']}" if i["value"] in GENERAL_NAMES else str(i["value"]).upper()
            i["label"], i["effect"] = "General tolerance for every size without one of its own", ""
            continue
        f = next((f for f in (rows.get(i["part"]) or {"features": []})["features"] if f.get("id") == i["feature"]), None)
        i["text"] = words(i, units)
        if f:
            i["label"], i["effect"] = label(i, f), effect(i, f, sizes, rows[i["part"]]["plan"])


def suggest(out, data, by="", before_ai=None, write=True):
    """Check suggestions and file them for approval. Returns (review, problems). What has a problem is left out.

    data: {"by", "summary", "general": {value, reason}, "parts": {id: {"role", "plan", "plan_reason", "tolerances": [...], "questions": [...]}},
    "questions": [...]}. New suggestions for a part replace the open ones. What was decided stays in the list, so that it can be taken back.
    before_ai: {part: its plan before the tool changed it}, when the set has been drawn with the new plan already."""
    man, review, bad = manifest(out), load(out), []
    if not isinstance(data, dict):
        raise ValueError("suggestions must be an object")
    odd = set(data) - {"by", "summary", "general", "parts", "questions"}
    if odd:
        raise ValueError(f"unknown key {', '.join(sorted(odd))}. Known keys: by, summary, general, parts, questions")
    rows = {s["part"]: s for s in man["sheets"] if s.get("part")}
    listed = {p["id"] for p in man["parts"]}
    before = {(i["part"], *_key(i), str(i["value"]), tuple(i.get("datums") or ())): i for i in review["items"] if i["type"] != "general"}
    asked = {(q["part"], q["question"]): q for q in review["questions"]}
    planned = {v["part"]: v for v in review["views"]}
    printed = {(pid, *_key(e), str(e["value"]), tuple(e.get("datums") or ())) for pid, p in man["options"]["parts"].items() for e in p.get("tolerances") or []}

    def number(letter):
        review["next"] += 1
        return f"{letter}{review['next'] - 1}"

    def question(q, pid):
        try:
            if not isinstance(q, dict) or set(q) - {"topic", "question", "why", "part"}:
                raise ValueError("a question has the keys topic, question and why")
            topic = q.get("topic") if q.get("topic") in TOPICS else "other"
            text = _text(q.get("question"), 400, "the question")
            old = asked.get((pid, text))
            if old in review["questions"]:               # answered already
                return
            review["questions"].append(dict(id=old["id"] if old else number("Q"), part=pid, topic=topic, question=text, why=_text(q.get("why") or "", 400, "why", False),
                                            answer=old["answer"] if old else "", state=old["state"] if old else "open"))
        except ValueError as e:
            bad.append(f"{pid or 'set'}: {e}")
    general = data.get("general")
    if general:
        try:
            v = str(general.get("value", "")).strip()
            if v not in GENERAL_NAMES:
                raise ValueError(f"general: value must be one of {', '.join(GENERAL_NAMES)}")
            old = next((i for i in review["items"] if i["type"] == "general" and i["value"] == v), None)
            review["items"] = [i for i in review["items"] if i["type"] != "general" or i["state"] != "proposed" and i is not old]
            same = old is not None
            review["items"].insert(0, dict(id=old["id"] if same else number("T"), part="", type="general", feature="", value=v, reason=_sentence(general.get("reason"), "the reason"),
                                           confidence=general.get("confidence") if general.get("confidence") in SURE else "medium",
                                           state=old["state"] if same else "accepted" if man["options"]["general_tolerance"] == v else "proposed"))
        except (ValueError, AttributeError) as e:
            bad.append(str(e))
    parts = data.get("parts") or {}
    if not isinstance(parts, dict):
        raise ValueError("parts must be an object: {\"P003\": {...}}")
    for pid, p in parts.items():
        if pid not in listed or not isinstance(p, dict):
            bad.append(f"{pid}: there is no such part. There are {', '.join(sorted(listed))}")
            continue
        review["items"] = [i for i in review["items"] if i["part"] != pid or i["state"] != "proposed"]
        review["questions"] = [q for q in review["questions"] if q["part"] != pid or q["state"] != "open"]
        if p.get("plan") is not None:
            review["views"] = [v for v in review["views"] if v["part"] != pid]
        odd = set(p) - {"role", "plan", "plan_reason", "tolerances", "questions"}
        if odd:
            bad.append(f"{pid}: unknown key {', '.join(sorted(odd))}")
        if p.get("role"):
            review["roles"][pid] = _text(str(p["role"]), 300, "role")
        for q in p.get("questions") or []:
            question(q, pid)
        if pid not in rows:
            if p.get("tolerances") or p.get("plan"):
                bad.append(f"{pid}: it has no detail sheet, so there is nothing to change on one")
            continue
        if p.get("plan") is not None:
            now, was = (man["options"]["parts"].get(pid) or {}).get("plan") or {}, planned.get(pid)
            first = was["before"] if was else (before_ai or {}).get(pid, {}) if p["plan"] == now else now      # equal: the tool has drawn it already
            try:
                Options.from_dict({"parts": {pid: {"plan": p["plan"]}}})
                if p["plan"] != first:
                    same = was and was["plan"] == p["plan"]
                    review["views"].append(dict(id=was["id"] if same else number("V"), part=pid, plan=p["plan"], before=first, changes=_describe_plan(first, p["plan"]),
                                                reason=_sentence(p.get("plan_reason"), "plan_reason"), state=was["state"] if same else "accepted"))
            except ValueError as e:
                bad.append(f"{pid}.plan: {e}")
        seen = set()
        for q in p.get("tolerances") or []:
            try:
                e, f = check(q, rows[pid])
                if _key(e) in seen:
                    raise ValueError(f"{e['feature']}: {e.get('symbol') or e['type']} is suggested twice")
                reason = _sentence(q.get("reason"), f"{e['feature']}: the reason")
                seen.add(_key(e))
                whole = (pid, *_key(e), str(e["value"]), tuple(e.get("datums") or ()))
                old = before.get(whole)
                if old:
                    review["items"] = [i for i in review["items"] if i is not old]
                review["items"].append(dict(id=old["id"] if old else number("T"), part=pid, **e, reason=reason,
                                            confidence=q.get("confidence") if q.get("confidence") in SURE else "medium", state=old["state"] if old else "accepted" if whole in printed else "proposed"))
            except ValueError as e:
                bad.append(f"{pid}: {e}")
    if "questions" in data:
        review["questions"] = [q for q in review["questions"] if q["part"] or q["state"] != "open"]
        for q in data.get("questions") or []:
            question(q, q.get("part", "") if isinstance(q, dict) and q.get("part") in listed else "")
    if data.get("summary"):
        review["summary"] = _text(str(data["summary"]), 1200, "summary")
    review["by"] = _text(str(by or data.get("by") or review["by"] or "AI"), 60, "by")
    review["made"] = time.strftime("%Y-%m-%d %H:%M")
    review["problems"] = bad
    review["left"] = [pid for pid in review.get("left") or () if pid in rows and pid not in parts]           # what a review that stopped early did not get to
    _refresh(review, man)
    if write:
        save(out, review)
    return review, bad


def decide(out, decisions):
    """What the person says: {"T3": {"state": "accepted"}, "T4": {"state": "accepted", "value": "k5"}, "V1": {"state": "rejected"}, "Q2": {"answer": "S355"}}."""
    man, review = manifest(out), load(out)
    by_id = {q["id"]: q for k in ("items", "views", "questions") for q in review[k]}
    for i, d in decisions.items():
        q = by_id.get(i)
        if q is None or not isinstance(d, dict):
            raise ValueError(f"There is no {i} in this review. There are {', '.join(by_id) or 'none'}")
        if i.startswith("Q"):
            q["answer"] = _text(str(d.get("answer", q["answer"])), 400, "answer", False)
            q["state"] = d["state"] if d.get("state") in ("open", "done") else "done" if q["answer"] else "open"
            continue
        if d.get("state", q["state"]) not in STATES:
            raise ValueError(f"{i}: state must be one of {', '.join(STATES)}")
        value = d.get("value")
        if value not in (None, "") and str(value) != str(q.get("value")) and not i.startswith("V"):
            value = str(value).strip()
            if q["type"] == "general":
                Options.from_dict({"general_tolerance": value})
            else:
                try:
                    new = {**_entry(q), "value": value if q["type"] == "size" else float(value)}
                    check_entry(new)
                except ValueError as e:
                    raise ValueError(f"{i}: {e}") from None
                value = new["value"]
            q.setdefault("suggested", q["value"])
            q["value"] = value
        q["state"] = d.get("state", q["state"])
        if q["state"] == "accepted" and not i.startswith("V"):                   # only one value can stand at a feature
            for other in review["items"]:
                if other is not q and other["state"] == "accepted" and (other["part"], *_key(other)) == (q["part"], *_key(q)):
                    other["state"] = "rejected"
    _refresh(review, man)
    save(out, review)
    return review


def apply(review, options):
    """The options with everything that has been accepted. A suggestion that nobody has accepted changes nothing."""
    o = json.loads(json.dumps(options))
    parts = o.setdefault("parts", {})
    for i in review["items"]:
        if i["type"] == "general":
            if i["state"] == "accepted":
                o["general_tolerance"] = str(i["value"])
            elif o.get("general_tolerance") in (str(i["value"]), str(i.get("suggested"))):
                o["general_tolerance"] = ""
            continue
        own = parts.setdefault(i["part"], {})
        new, mine = [_entry(i)] if i["state"] == "accepted" else [], (str(i["value"]), str(i.get("suggested", i["value"])))
        own["tolerances"] = [e for e in own.get("tolerances") or [] if _key(e) != _key(i) or not new and str(e["value"]) not in mine] + new
    for v in review["views"]:
        parts.setdefault(v["part"], {})["plan"] = v["plan"] if v["state"] == "accepted" else v["before"]
    for q in review["questions"]:
        if q["answer"] and q["part"] and q["topic"] in ("material", "finish"):
            parts.setdefault(q["part"], {})[q["topic"]] = q["answer"]
        if q["topic"] == "coating" and q["answer"].lower() in ("before", "after"):
            o["coating"] = q["answer"].lower()
    for pid in list(parts):
        parts[pid] = {k: v for k, v in parts[pid].items() if v not in ("", None, [], {})}
        if not parts[pid]:
            del parts[pid]
    Options.from_dict(o)
    return o


def pending(review, man):
    """Would drawing again change anything? True when something was accepted or rejected since the set was drawn."""
    full = lambda o: Options.from_dict(o).to_dict()
    return full(apply(review, man["options"])) != full(apply(dict(items=[], views=[], questions=[]), man["options"]))


def table(review):
    """The review as text, for a terminal or a chat."""
    L = [review["summary"], ""] if review["summary"] else []
    mark = {"proposed": " ", "accepted": "+", "rejected": "-"}
    for i in review["items"]:
        L += [f"[{mark[i['state']]}] {i['id']:4} {i['part'] or 'all':5} {i['text']:26} {i['label']}" + ("   (no longer on the sheet)" if i.get("stale") else ""),
              f"            {i['reason']}" + (f" {i['effect']}" if i.get("effect") else "") + (f" [{i['confidence']} confidence]" if i["confidence"] != "high" else "")]
    for v in review["views"]:
        L += [f"[{mark[v['state']]}] {v['id']:4} {v['part']:5} {'; '.join(v['changes'])}", f"            {v['reason']}"]
    for q in review["questions"]:
        L += [f"[?] {q['id']:4} {q['part'] or 'all':5} {q['question']}" + (f"  ANSWER: {q['answer']}" if q["answer"] else "")] + ([f"            {q['why']}"] if q["why"] else [])
    return "\n".join(L) if L else "Nothing has been suggested yet."
