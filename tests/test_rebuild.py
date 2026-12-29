"""The rebuild check: a part is built again from what is printed on its sheet, and compared with the model."""
import asyncio
import copy
import dataclasses
import json
import math
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode

import pytest
import solids
from conftest import ROOT
from fake_ai import KEY, Fake
from readings import MM, READINGS, poly, step
from test_review import LOCAL, SCRIPTS, another, job, post, web  # noqa: F401  (another, job and web are fixtures)
from test_web import wait

from mechdraw import rebuild
from mechdraw.ai import providers
from mechdraw.ai.agents import Review
from mechdraw.ai.programs import KNOWN
from mechdraw.ai.rebuilder import CORRECTIONS, READINGS as TWICE, Rebuild

FILES = {"bearing": "bearing_unit.step", "bracket": "bracket_vise.step"}


@pytest.fixture(scope="module")
def parts(sets):
    """{title: (solid, row of the sheet, options of the set)}"""
    return {row["title"]: (shape, row, sets[k].man["options"]) for k, f in FILES.items() for shape, row in rebuild.models(ROOT / "examples" / f, sets[k].dir).values()}


def judge(parts, title, steps):
    shape, row, opts = parts[title]
    return rebuild.judged(shape, dict(steps=steps), rebuild.texts_of(row), opts, rebuild.zero(row))


def said(r):
    return " ".join(d["text"] for d in r["differences"])


# ------------------------------------------------------------------- the numbers
def test_what_counts_as_a_printed_size():
    sizes, counts = rebuild.read(["4X Ø9 THRU", "2X M8 X 1.25 ↧ 14", "R.315", "1 X 45°", "SECTION A-A", "SCALE 1:2", "Ø62 H7 (+0.030/0)", "Ra 3.2", "3. FILLETS R2", "│⌖│Ø0.2│A│", "6X EQ SP ON PCD 79"])
    assert {9, 8, 1.25, 14, 0.315, 1, 45, 62, 2, 79} <= set(sizes) and counts == {4, 2, 6}
    assert not {0.03, 3.2, 7, 3, 4, 6} & set(sizes)


@pytest.mark.parametrize("text,value", [("62-14", 48), ("-96/2", -48), ("(96-62)/2", 17), ("2*14", 28), ("62*cos(90)", 0), ("4*14", 56), ("0", 0), ("sqrt(62*62)", 62)])
def test_sums_of_printed_numbers(text, value):
    assert rebuild.Sums(["Ø96", "62", "4X 14"])(text, "x") == pytest.approx(value)


@pytest.mark.parametrize("text", ["48", "62+1", "96/3", "2", "62-2", "4", "__import__('os')", "[62][0]", "62**62", "'62'", "62 if 62 else 96", "", "62/0", "abs(62)", "sqrt(0-62)", "(" * 500])
def test_everything_else_is_refused(text):
    with pytest.raises(ValueError):
        rebuild.Sums(["Ø96", "62", "4X 14"])(text, "x")


def test_an_arm_is_a_belt_around_a_circle_and_two_corners():
    """Checked against the area of its three pieces: a triangle, two right triangles at the tangent points, and the sector between them."""
    loop = dict(kind="hull", points=[dict(a="0", b="0", r="17"), dict(a="62", b="26"), dict(a="62", b="-26")])
    body, _ = rebuild.build(dict(steps=[dict(what="Arm", op="add", shape="extrude", axis="z", **{"from": "0"}, to="1", profile=[loop])]), ["R17", "62", "26", "1"])
    far = math.hypot(62, 26)
    sector = 2 * math.pi - 2 * math.atan2(26, 62) - 2 * math.acos(17 / far)
    assert rebuild._volume(body)[0] == pytest.approx(62 * 26 + 17 * math.sqrt(far ** 2 - 17 ** 2) + 17 ** 2 * sector / 2, rel=1e-6)


def test_inches():
    num = rebuild.Sums([".472", "M8 X 1.25"], 25.4)
    assert num(".472", "x") == pytest.approx(11.9888) and num.plain("8-1.25", "x") == 6.75


# --------------------------------------------------------- the sheets of the examples
@pytest.mark.parametrize("title", READINGS)
def test_the_sheets_say_enough(parts, title):
    """If this fails after a change of the generator, a size has gone from the sheet. See readings.py."""
    r = judge(parts, title, READINGS[title])
    assert r.get("same"), r.get("refused") or r["differences"]
    assert r["rebuilt"] == pytest.approx(r["volume"], rel=2e-3 if parts[title][2]["units"] == "in" else 1e-6)


def test_a_sheet_with_an_added_cut_says_enough():
    """What stands between the two plates is only in section E-E, measured from the hole that can be seen there."""
    body = solids.tab_behind()
    sheet, plan, opts = solids.draw(body, parts={"P001": {"plan": {"front": "+z", "up": "+y"}}})
    wedge = poly(("25-11", "42-28"), ("25+13", "42-28"), ("25+5", "42-14"), ("25-7", "42-14"))
    steps = [step("Plate", "add", "extrude", "z", "0", "-8", profile=poly(("0", "0"), ("120", "0"), ("120", "60"), ("0", "60"))),
             step("Tab", "add", "extrude", "z", "-26", "-32", profile=poly(("8", "10"), ("8+34", "10"), ("8+34", "10+40"), ("8", "10+40"))),
             step("Wedge, section E-E", "add", "extrude", "z", "-8", "-26", profile=wedge),
             step("Hole in the plate", "cut", "hole", "z", "0", "-8", at=[dict(a="25", b="42")], d="8"),
             step("Hole in the tab", "cut", "hole", "z", "-26", "-32", at=[dict(a="25", b="42")], d="8"),
             step("Large hole", "cut", "hole", "z", "0", "-8", at=[dict(a="90", b="30")], d="20")]
    r = rebuild.judged(body, dict(steps=steps), [w[0] for w in rebuild.words(sheet)], dataclasses.asdict(opts), plan.origin)
    assert r.get("same"), r.get("refused") or r["differences"]


def test_a_fillet_goes_into_inside_corners_only():
    """A block 10 high on a plate: the four edges at its foot are inside corners, the four edges of the plate at the same height are not."""
    block = lambda what, a, lo, hi: step(what, "add", "extrude", "z", lo, hi, profile=poly((f"-{a}/2", f"-{a}/2"), (f"{a}/2", f"-{a}/2"), (f"{a}/2", f"{a}/2"), (f"-{a}/2", f"{a}/2")))
    steps = [block("Plate", "50", "0", "10"), block("Block", "20", "10", "10+10")]
    texts = ["50", "20", "10", "R3"]
    volume = lambda *more: rebuild._volume(rebuild.build(dict(steps=[*steps, *more]), texts)[0])[0]
    fillet = dict(what="Fillet", op="round", size="3", edges=[dict(z="10", side="corner")])
    foot, corners = 4 * 20 * (9 - 9 * math.pi / 4), 8 * (22.5 - 27 * math.pi / 4)           # four straight fillets, which meet in a mitre
    assert volume(fillet) - volume() == pytest.approx(foot + corners, rel=1e-4)


def change(title, n, **new):
    s = copy.deepcopy(READINGS[title])
    s[n] |= new
    return s


WRONG = {                                                # what somebody could misread, and what the comparison has to say
    "a hole 1 mm away": ("BASE PLATE", change("BASE PLATE", 2, at=[dict(a=a, b=b) for a, b in (("12+1", "12"), ("12+156", "12"), ("12", "12+96"), ("12+156", "12+96"))]), "built 1 mm away"),
    "another diameter": ("END COVER", change("END COVER", 1, d="8"), "it was built with Ø8"),
    "a hole left out": ("HOUSING", READINGS["HOUSING"][:7], "Ø9 along y"),
    "too short": ("SHAFT", change("SHAFT", 1, **{"to": "21-25/2+3"}), ""),
    "a feature on the wrong side": ("END COVER", change("END COVER", 1, at=[dict(a="79/2-8", b="0")]), "built 8 mm away"),
    "a feature that is not there": ("ANGLE BRACKET", [*READINGS["ANGLE BRACKET"], step("Extra", "cut", "hole", "y", "0", ".472", at=[dict(a="2.756", b=".551+1.260/2")], d=".335")], "the part has nothing there")}


@pytest.mark.parametrize("name", WRONG)
def test_mistakes_are_found(parts, name):
    title, steps, says = WRONG[name]
    r = judge(parts, title, steps)
    assert "refused" not in r and not r["same"] and r["off"] > r["tolerance"] and says in said(r)


def test_a_moved_hole_shows_although_the_volume_agrees(parts):
    title, steps, _ = WRONG["a feature on the wrong side"]
    r = judge(parts, title, steps)
    assert abs(r["rebuilt"] / r["volume"] - 1) < 5e-3 and not r["same"]


def turned(steps):
    """The same reading by somebody who took another view as the front: x, y, z become y, z, x."""
    after, out = dict(x="y", y="z", z="x"), copy.deepcopy(steps)
    flip = lambda axis, q: q | dict(a=q.get("b", ""), b=q.get("a", "")) if axis in "xy" else q          # the order of a and b is always x, y, z
    for s in out:
        old, s["axis"] = s["axis"], after[s["axis"]]
        s["at"] = [flip(old, q) for q in s.get("at", [])]
        for p in s.get("profile", []):
            p["points"] = [flip(old, q) for q in p["points"]]
        s["copies"] = [flip(c["axis"], c) | dict(axis=after[c["axis"]]) for c in s.get("copies", [])]
    return out


def test_the_reader_may_choose_the_front_but_not_a_mirror_image(parts):
    jaw = READINGS["CLAMP JAW"]
    assert judge(parts, "CLAMP JAW", turned(jaw))["same"]
    chiral = [*jaw, step("Hole that has a left and a right", "cut", "hole", "y", "0", "1.024", at=[dict(a=".472/2", b=".315/2")], d=".315/2")]
    shape, row, opts = parts["CLAMP JAW"]
    texts = rebuild.texts_of(row)
    body = rebuild.build(dict(steps=chiral), texts, 25.4)[0]
    other = copy.deepcopy(chiral)
    other[-1]["at"][0]["a"] = "2.362-.472/2"
    assert rebuild.compare(body, dict(steps=turned(chiral)), texts, opts)["same"] and not rebuild.compare(body, dict(steps=other), texts, opts)["same"]


# ------------------------------------------------------------------- what the reader hears
@pytest.mark.parametrize("steps,says", [
    ([], "no steps"),
    ([step("Plate", "add", "extrude", "z", "0", "17", profile=READINGS["BASE PLATE"][0]["profile"])], "17 is not printed on the sheet"),
    ([step("Plate", "cut", "extrude", "z", "0", "16", profile=READINGS["BASE PLATE"][0]["profile"])], "first step must add"),
    ([READINGS["BASE PLATE"][0], step("Hole", "cut", "hole", "z", "16", "0", at=[dict(a="-12", b="-12")], d="9")], "takes nothing away"),
    ([READINGS["BASE PLATE"][0], step("Far away", "add", "extrude", "z", "180", "180+16", profile=READINGS["BASE PLATE"][0]["profile"])], "2 separate bodies"),
    ([READINGS["BASE PLATE"][0], dict(what="Edge", op="bevel", size="1", edges=[dict(z="9")])], "no edge at that place"),
    ([step("Bow tie", "add", "extrude", "z", "0", "16", profile=[dict(kind="polygon", points=[dict(a=a, b=b) for a, b in (("0", "0"), ("180", "120"), ("180", "0"), ("0", "120"))])])], "Step 1 (Bow tie)"),
    (["text"], "no steps"), ([dict(op="add")], "axis must be")])
def test_steps_that_cannot_be_built(parts, steps, says):
    r = rebuild.tried(dict(steps=steps), rebuild.texts_of(parts["BASE PLATE"][1]))
    assert not r["ok"] and says in r["why"]


def test_the_reader_gets_the_sheet_and_nothing_else(sets, tmp_path):
    made = rebuild.hand_out(sets["bracket"].dir, tmp_path, ["P001"])
    assert [d.name for d in made] == ["P001"]
    assert {f.name for f in made[0].iterdir()} == {"TASK.md", "try.py", "sheet.json", "sheet.png", *(f"sheet_part{n}.png" for n in (1, 2, 3, 4))}
    texts = "".join((made[0] / f).read_text(encoding="utf-8") for f in ("TASK.md", "try.py", "sheet.json"))
    assert ".step" not in texts.lower() and str(sets["bracket"].dir) not in texts and "1.417" in texts
    assert not re.search(r"108[,.]?[67]\d\d", texts) and "features" not in json.loads((made[0] / "sheet.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------------- results
@pytest.fixture
def out(sets, tmp_path):
    shutil.copytree(sets["bracket"].dir, tmp_path / "out")
    return tmp_path / "out"


def run(*a, **kw):
    return subprocess.run([sys.executable, "-m", "mechdraw", *map(str, a)], cwd=ROOT, capture_output=True, encoding="utf-8", **kw)


def test_the_terminal_route(out, tmp_path):
    model, box = ROOT / "examples" / "bracket_vise.step", tmp_path / "readers"
    r = run("rebuild", model, "-o", out, "--hand-out", box)
    assert r.returncode == 0 and "TASK.md" in r.stdout
    assert run("rebuild", model, "-o", out, "--hand-in", box).returncode == 2                                    # nobody has read anything yet
    good, bad = READINGS["ANGLE BRACKET"], change("CLAMP JAW", 1, at=[dict(a=".472", b=".512"), dict(a="1.417", b=".512")])
    for pid, steps in (("P001", good), ("P002", bad)):
        (box / pid / "recipe.json").write_text(json.dumps(dict(steps=steps, missing=["Depth of the slot"] if pid == "P001" else [])), encoding="utf-8")
    t = subprocess.run([sys.executable, box / "P001" / "try.py"], cwd=tmp_path, capture_output=True, encoding="utf-8")        # from any folder
    assert t.returncode == 0 and "3.543 x 2.756 x 2.362 in" in t.stdout and (box / "P001" / "mine.png").is_file(), t.stdout + t.stderr
    r = run("rebuild", model, "-o", out, "--hand-in", box, "--by", "Somebody")
    assert r.returncode == 1 and "REBUILT, the same part" in r.stdout and "DIFFERENT" in r.stdout and "0.473 in away" in r.stdout and "Not on the sheet: Depth of the slot" in r.stdout
    have = rebuild.load(out)
    assert [(p, q["state"], q["by"], q["valid"]) for p, q in have.items()] == [("P001", "passed", "Somebody", True), ("P002", "failed", "Somebody", True)]
    assert run("rebuild", model, "-o", out, "--show", "--part", "P001").returncode == 0 and "Rebuilt from the sheets" in run("check", out).stdout

    f = out / next(s for s in rebuild.manifest(out)["sheets"] if s["part"] == "P001")["files"]["svg"]            # the sheet changes: the proof is void
    f.write_text(f.read_text(encoding="utf-8").replace("1.417", "1.418"), encoding="utf-8")
    assert not rebuild.load(out)["P001"]["valid"] and rebuild.load(out)["P002"]["valid"]
    r = run("rebuild", model, "-o", out, "--show", "--part", "P001")
    assert r.returncode == 1 and "has changed since" in r.stdout
    r = run("rebuild", model, "-o", out, "--hand-in", box, "--part", "P001")
    assert r.returncode == 2 and "Hand them out again" in r.stderr


def test_an_older_set_is_drawn_again_first(out):
    f = out / "manifest.json"
    man = json.loads(f.read_text(encoding="utf-8"))
    for s in man["sheets"]:
        s.pop("words")
    f.write_text(json.dumps(man), encoding="utf-8")
    r = run("rebuild", ROOT / "examples" / "bracket_vise.step", "-o", out, "--show")
    assert r.returncode == 2 and "older version" in r.stderr


# ----------------------------------------------------------------- an AI model as the reader
@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.shutdown()


def full(steps, missing=(), agrees=False):
    """An answer in the form of the schema, where no field may be left out."""
    from mechdraw.ai.rebuilder import RECIPE

    def fill(schema, v):
        if schema["type"] == "object":
            return {k: fill(q, (v or {}).get(k)) for k, q in schema["properties"].items()}
        return [fill(schema["items"], q) for q in v or []] if schema["type"] == "array" else v or ""
    return fill(RECIPE, dict(steps=steps, missing=list(missing))) | dict(agrees=agrees)


def reader(fake, reply):
    """Answers by the part that is on the sheet. reply(title, number of the question about it) -> an answer"""
    asked = {}

    def answer(schema, data):
        texts = {w[0] for w in data["words on the sheet, with their place in mm from the bottom left corner"]}
        title = "ANGLE BRACKET" if texts & {"2.756", "90"} else "CLAMP JAW"
        asked[title] = asked.get(title, 0) + 1
        return reply(title, asked[title])
    fake.answer = answer
    return asked


def test_an_ai_model_reads_the_sheets(out, fake):
    """It first writes a number that is not printed, then a wrong place, sees its own solid, corrects itself, and agrees."""
    def reply(title, n):
        steps = READINGS[title]
        if title == "ANGLE BRACKET" and n < 3:
            steps = change(title, 3, **({"d": ".34"} if n == 1 else {"at": [dict(a="2.205", b=".472"), dict(a="2.205", b="1.417")]}))
        return full(steps, agrees=n >= 4 if title == "ANGLE BRACKET" else n >= 2)
    asked = reader(fake, reply)
    ai = providers.connect("other", "model-a", KEY, fake.url + "/v1")
    log = []
    got, problems = Rebuild(ai, ROOT / "examples" / "bracket_vise.step", out, say=lambda f, m: log.append(m)).run()
    assert not problems and {p: (r["state"], r["tries"]) for p, r in got.items()} == {"P001": ("passed", 1), "P002": ("passed", 1)} and rebuild.load(out)["P001"]["by"].endswith("model-a")
    assert asked == {"ANGLE BRACKET": 4, "CLAMP JAW": 2} and any("The same part came out of" in m for m in log)
    sent = [json.dumps(b) for _, b in fake.calls]
    assert any("0.34 is not printed on the sheet" in s for s in sent) and all(s.count("image_url") >= 5 for s in sent)
    for r in got.values():                                # it never hears how large the part really is, or that a model exists somewhere
        assert not any(str(r["volume"]) in s or str(round(r["volume"] / 25.4 ** 3, 3)) in s for s in sent)
    assert not any(s in t for t in sent for s in ("bracket_vise", "differences", str(out)))


def test_a_sheet_that_does_not_say_enough(out, fake):
    """Two readings from nothing, then the result stands: what differs, and what the reader missed."""
    asked = reader(fake, lambda title, n: full(READINGS[title][:-1] if title == "ANGLE BRACKET" else change(title, 0, to="99"), ["Position of the slots"], agrees=True))
    ai = providers.connect("other", "model-a", KEY, fake.url + "/v1")
    got, _ = Rebuild(ai, ROOT / "examples" / "bracket_vise.step", out).run()
    a, b = got["P001"], got["P002"]
    assert a["state"] == "failed" and a["tries"] == TWICE and a["missing"] == ["Position of the slots"] and a["rebuilt"] > a["volume"]
    assert b["state"] == "open" and "99 is not printed on the sheet" in b["refused"] and asked["CLAMP JAW"] == TWICE * (1 + CORRECTIONS)
    assert "NOT REBUILT" in rebuild.table(rebuild.load(out)) and "Not on the sheet: Position of the slots" in rebuild.table(got)


def test_the_view_planner_hears_what_went_wrong(out, fake, tmp_path):
    row = next(s for s in rebuild.manifest(out)["sheets"] if s["part"] == "P002")
    found = dict(state="failed", number="CB-002", title="CLAMP JAW", missing=["Depth of the holes"], units="in", differences=[dict(text="The hole Ø0.268 along z: nothing like it was built", off=3)])
    rebuild.save(out, {"P002": found | dict(sheet=rebuild.stamp(out, row))})
    options = tmp_path / "options.json"
    options.write_text(json.dumps(rebuild.manifest(out)["options"]), encoding="utf-8")
    ai = providers.connect("other", "model-a", KEY, fake.url + "/v1")
    r = Review(ai, ROOT / "examples" / "bracket_vise.step", out, options, parts=["P002"])
    r.function, r.roles, r.names = "A vise", {}, {"P002": "Clamp jaw"}
    try:
        r.plan_views("P002")
    finally:
        shutil.rmtree(r.scratch, ignore_errors=True)
    asked = json.dumps(fake.calls[0][1])
    assert "nothing like it was built" in asked and "Depth of the holes" in asked and "Another part came out" in asked
    rebuild.save(out, {"P002": found | dict(sheet="another")})
    assert rebuild.told(out, "P002") is None              # a result for a sheet that is gone says nothing


# --------------------------------------------------------------------- on the page
def test_the_test_from_the_page_with_a_key(web, job, fake):
    url, jid = fake.url + "/v1", job["id"]
    assert job["testable"] and job["rebuild"] == {} and "words" not in job["result"]["sheets"][-1] and "readers" not in job
    assert web.get(f"/api/jobs/{jid}/ai", headers=LOCAL).json()["rebuild"]["requests"] == [2, 10]                         # for one sheet
    reader(fake, lambda title, n: full(MM[title], agrees=n >= 2))
    ask = lambda **b: post(web, f"/api/jobs/{jid}/rebuild", dict(provider="other", model="model-a", base_url=url) | b)
    assert ask(parts="P001,P099").status_code == 422 and ask(model="").status_code == 422
    assert post(web, "/api/ai/models", dict(provider="other", key=KEY, base_url=url)).status_code == 200
    assert ask(parts="P001").status_code == 202 and ask().status_code == 409
    j = wait(web, jid, "done")
    assert not j["error"] and j["task"] == "rebuild" and {p: r["state"] for p, r in j["rebuild"].items()} == {"P001": "passed"} and "steps" not in j["rebuild"]["P001"]
    assert KEY not in json.dumps(j) and not [f for f in (web.app_module.DATA / jid).rglob("*") if f.is_file() and KEY.encode() in f.read_bytes()]

    web.post(f"/api/jobs/{jid}/draw", json=j["options"] | {"parts": {"P002": {"material": "BRASS"}}})            # another sheet changes: this result still counts
    j = wait(web, jid, "done")
    assert j["rebuild"]["P001"]["valid"]
    web.post(f"/api/jobs/{jid}/draw", json=j["options"] | {"parts": {"P001": {"material": "BRASS"}}})            # this sheet changes: it does not
    j = wait(web, jid, "done")
    assert not j["rebuild"]["P001"]["valid"]
    fake.fault = lambda *a: (429, "slow down") if "2.756" not in json.dumps(a) else None
    ask()
    j = wait(web, jid, "done")
    assert j["error"] and j["result"]["sheets"]           # an answer that never comes leaves the drawings, and says why


@pytest.fixture
def asked(tmp_path, monkeypatch):
    """Claude Code and Codex read both sheets correctly. A function that lists the questions they have had."""
    f, log = tmp_path / "readings.json", tmp_path / "log"
    f.write_text(json.dumps({"90": full(MM["ANGLE BRACKET"], agrees=True), "": full(MM["CLAMP JAW"], agrees=True)}), encoding="utf-8")
    monkeypatch.setenv("FAKE_READINGS", str(f))
    monkeypatch.setenv("FAKE_LOG", str(log))
    return lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []


@SCRIPTS
@pytest.mark.parametrize("who, by", [("claude-code", "Claude Code, claude-test-1"), ("codex", "Codex")])
def test_the_test_from_the_page_with_a_plan(web, job, who, by, asked):
    jid = job["id"]
    wait(web, jid, "done")
    assert post(web, f"/api/jobs/{jid}/rebuild", dict(provider=who)).status_code == 202
    j = wait(web, jid, "done")
    assert not j["error"] and {p: (r["state"], r["by"]) for p, r in j["rebuild"].items()} == {"P001": ("passed", by), "P002": ("passed", by)}
    assert len(asked()) == 4 and all(a["pictures"] >= 5 for a in asked()) and not any(s in json.dumps(asked()) for s in ("bracket_vise", jid, str(ROOT)))       # nothing that leads to the model


DETAILS = dict(assembly_sheet=False, exploded_sheet=False)


@SCRIPTS
def test_the_test_follows_the_drawing(web, another, asked):
    """The switch above the button that draws. The server goes on by itself, so nobody has to keep the page open."""
    draw = lambda wish="", headers=LOCAL, **parts: web.post(f"/api/jobs/{another}/draw{wish}", headers=headers, json=DETAILS | dict(parts=parts)).status_code
    assert draw("?rebuild_by=codex", {}) == 403 and draw("?rebuild_by=nobody") == 422 and web.get(f"/api/jobs/{another}").json()["state"] == "done"         # refused before anything is drawn
    assert draw() == 202
    j = wait(web, another, "done")
    assert j["task"] == "draw" and j["rebuild"] == {} and not asked()                                                                # switched off: no AI
    assert draw("?rebuild_by=codex&rebuild_model=gpt-a") == 202
    j = wait(web, another, "done")
    assert j["task"] == "rebuild" and not j["error"] and {p: r["state"] for p, r in j["rebuild"].items()} == {"P001": "passed", "P002": "passed"} and [a["model"] for a in asked()] == ["gpt-a"] * 4
    draw("?rebuild_by=codex")
    j = wait(web, another, "done")
    assert j["task"] == "draw" and len(asked()) == 4 and all(r["valid"] for r in j["rebuild"].values())                              # the same sheets again: nothing to find out
    draw("?rebuild_by=codex", P001=dict(material="BRASS"))
    j = wait(web, another, "done")
    assert j["task"] == "rebuild" and len(asked()) == 6 and all(r["valid"] and r["state"] == "passed" for r in j["rebuild"].values())    # only the sheet that has changed


@SCRIPTS
def test_the_drawings_are_there_when_nobody_can_test_them(web, another, monkeypatch):
    monkeypatch.setenv("FAKE_SIGNED_IN", "no")
    KNOWN.clear()
    for who, why in (("claude-code", "Claude Code is not signed in. Type claude in a terminal"), ("openai", "Choose a model")):
        assert web.post(f"/api/jobs/{another}/draw?rebuild_by={who}", headers=LOCAL, json=DETAILS).status_code == 202
        j = wait(web, another, "done")
        assert j["result"]["sheets"] and j["task"] == "rebuild" and j["rebuild"] == {} and j["error"].startswith("The set is drawn, but nobody has rebuilt the parts from it. " + why)
    KNOWN.clear()
    monkeypatch.setattr(web.app_module, "connect", lambda *a: 1 / 0)                                         # and when something breaks that nobody has thought of
    then, why = asyncio.run(web.app_module.granted(web.app_module.DATA / another, dict(provider="other", model="model-a", base_url="")))
    assert then is None and why == "The set is drawn, but nobody has rebuilt the parts from it. ZeroDivisionError: division by zero"


def test_stop_ends_what_follows_the_drawing_too(web, another, fake, monkeypatch):
    app, url, job, go, here = web.app_module, fake.url + "/v1", f"/api/jobs/{another}", threading.Event(), threading.Event()
    reader(fake, lambda title, n: full(MM[title]) if go.wait(60) else "")
    assert post(web, "/api/ai/models", dict(provider="other", key=KEY, base_url=url)).status_code == 200
    draw = lambda: web.post(f"{job}/draw?{urlencode(dict(rebuild_by='other', rebuild_model='model-a', rebuild_url=url))}", headers=LOCAL, json=DETAILS).status_code

    async def slow(b, have):
        here.set()
        while another not in app.CANCELLED:
            await asyncio.sleep(0.02)
        return await asked(b, have)
    asked = app.asked
    with monkeypatch.context() as m:
        m.setattr(app, "asked", slow)
        for moment in (lambda: wait(web, another, "drawing"), lambda: here.wait(60)):                         # while it is drawn, and while the server finds out who can do the test
            assert draw() == 202 and moment()
            assert web.post(f"{job}/cancel").json()["state"] == "ready"
            while another in app.RUNNING:
                time.sleep(0.05)
            assert web.get(job).json()["state"] == "ready" and not fake.calls
    assert draw() == 202
    wait(web, another, "rebuilding")
    while not fake.calls:
        time.sleep(0.05)
    assert not [f for f in (app.DATA / another).rglob("*") if f.is_file() and KEY.encode() in f.read_bytes()]
    j = web.post(f"{job}/cancel").json()
    go.set()
    assert j["state"] == "done" and j["error"] == "Cancelled" and j["result"]["sheets"] and j["rebuild"] == {}


def test_the_test_from_the_page_with_a_tool_of_ones_own(web, job, fake):
    jid = job["id"]
    wait(web, jid, "done")
    for path in ("readers", "compare", "rebuild"):
        assert web.post(f"/api/jobs/{jid}/{path}").status_code == 403                                             # no other page can start this
    assert web.post(f"/api/jobs/{jid}/compare", headers=LOCAL).status_code == 409
    r = web.post(f"/api/jobs/{jid}/readers", headers=LOCAL).json()
    box = web.app_module.readers_of(jid)
    assert r["parts"] == {"P001": "asked", "P002": "asked"} and str(box) in r["commands"][0]["text"] and not box.is_relative_to(ROOT) and not box.is_relative_to(web.app_module.DATA)
    assert "input.step" not in json.dumps(r) and not list(box.rglob("*.step")) and not list(box.rglob("manifest.json"))
    (box / "P002" / "recipe.json").write_text(json.dumps(dict(steps=MM["CLAMP JAW"][:1], missing=[])), encoding="utf-8")
    assert web.get(f"/api/jobs/{jid}").json()["readers"] == {"P001": "asked", "P002": "done"}
    assert web.post(f"/api/jobs/{jid}/readers", headers=LOCAL).json()["parts"]["P002"] == "done"                  # asking twice loses nothing
    assert web.post(f"/api/jobs/{jid}/compare", headers=LOCAL).status_code == 202
    j = wait(web, jid, "done")
    got = j["rebuild"]["P002"]
    assert not j["error"] and got["state"] == "failed" and got["by"] == "Your own AI tool" and "nothing like it was built" in got["differences"][0]["text"]
    assert rebuild.told(web.app_module.DATA / jid / "out", "P002")["differences"] and not rebuild.told(web.app_module.DATA / jid / "out", "P099")
    assert web.post(f"/api/jobs/{jid}/readers?again=true&parts=P001", headers=LOCAL).json()["parts"] == {"P001": "asked", "P002": "done"}
    assert web.post(f"/api/jobs/{jid}/readers?again=true", headers=LOCAL).json()["parts"]["P002"] == "asked" and web.post(f"/api/jobs/{jid}/readers?parts=P9", headers=LOCAL).status_code == 422
    web.delete(f"/api/jobs/{jid}")
    assert not box.exists()
