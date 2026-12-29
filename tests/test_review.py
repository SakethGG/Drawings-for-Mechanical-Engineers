"""The AI review: suggestions wait for a person, any model can make them, and a key goes nowhere else."""
import json
import os
import shutil
import stat
import subprocess
import sys
import time

import pytest
from conftest import ROOT, stand_ins
from fake_ai import KEY, Fake, answer
from fastapi.testclient import TestClient
from test_web import wait

from mechdraw import approval
from mechdraw.ai import providers
from mechdraw.ai.agents import Review, to_plan
from mechdraw.ai.programs import KNOWN, PROGRAMS
from mechdraw.standards import Options

HERE, LOCAL = "http://127.0.0.1", {"X-Mechdraw": "1"}
SCRIPTS = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins for the programs are scripts with a #! line")


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    import importlib
    mp = pytest.MonkeyPatch()
    mp.setenv("MECHDRAW_DATA", str(tmp_path_factory.mktemp("jobs")))
    for k in ("XDG_CONFIG_HOME", "APPDATA"):
        mp.setenv(k, str(tmp_path_factory.getbasetemp() / "config"))
    for p in providers.PROVIDERS.values():
        if p["env"]:
            mp.delenv(p["env"], raising=False)
    stand_ins(tmp_path_factory.mktemp("programs"), mp)
    import mechdraw.web.app as app
    importlib.reload(app)
    with TestClient(app.app, base_url=HERE, client=("127.0.0.1", 50000)) as c:
        c.app_module = app
        yield c
    KNOWN.clear()
    mp.undo()


@pytest.fixture(scope="module")
def job(web, tmp_path_factory):
    j = wait(web, web.post("/api/jobs", data={"example": "bracket_vise"}).json()["id"], "ready")
    web.post(f"/api/jobs/{j['id']}/draw", json={})
    j = wait(web, j["id"], "done")
    web.untouched = tmp_path_factory.mktemp("set") / "job"               # as it is now: the tests accept suggestions and draw it again
    shutil.copytree(web.app_module.DATA / j["id"], web.untouched)
    return j


@pytest.fixture
def out(web, job, tmp_path):
    """A copy of the finished set, without a review."""
    shutil.copytree(web.app_module.DATA / job["id"] / "out", tmp_path / "out", ignore=shutil.ignore_patterns("review.json"))
    return tmp_path / "out"


@pytest.fixture
def another(web, job):
    """The finished set as a job of its own, without a review or anything that another test has decided."""
    jid, data = f"{time.time_ns():016d}"[-16:], web.app_module.DATA
    shutil.copytree(web.untouched, data / jid)
    f = data / jid / "job.json"
    f.write_text(json.dumps(json.loads(f.read_text(encoding="utf-8")) | {"id": jid}), encoding="utf-8")
    yield jid
    web.delete(f"/api/jobs/{jid}")


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.shutdown()


POSITION = dict(feature="hole:x:8.5", type="geometric", symbol="position", value=0.2, datums=["A"], reason="The bolts must go in")


# -------------------------------------------------------------------- approval
def test_a_suggestion_is_checked_and_waits(out):
    bad = [POSITION | dict(feature="hole:x:8"), POSITION | dict(datums=["Q"]), POSITION | dict(value=0.21), POSITION | dict(reason=" "),
           dict(feature="hole:x:8.5", type="size", value="+0.1/0", reason="Own limits"), dict(feature="hole:x:8.5", type="size", value="h7", reason="Small letter"), "text"]
    r, left = approval.suggest(out, {"general": {"value": "m", "reason": "Usual"}, "parts": {"P001": {"tolerances": [POSITION, *bad]}, "P003": {"tolerances": [POSITION]}, "P099": {}}}, "Test")
    assert [(i["text"], i["state"]) for i in r["items"]] == [("ISO 2768-m", "proposed"), ("position 0.2 to A", "proposed")]
    assert len(left) == len(bad) + 2 and r["problems"] == left and "0.5 mm of room" in r["items"][1]["effect"] and r["items"][1]["label"].startswith("2 x holes Ø8.5, for hex bolt ISO 4017")
    options = approval.manifest(out)["options"]
    assert approval.apply(r, options) == options | {"parts": {}} and not approval.pending(r, approval.manifest(out))
    assert "T1" in approval.table(approval.load(out))
    with pytest.raises(ValueError, match="unknown key"):
        approval.suggest(out, {"tolerances": []})


def test_only_what_the_person_accepts_reaches_the_options(out):
    man = approval.manifest(out)
    r, _ = approval.suggest(out, {"general": {"value": "m", "reason": "Usual"}, "parts": {"P001": {
        "plan": {"views": ["front", "top"]}, "plan_reason": "Two views say it all", "tolerances": [POSITION], "questions": [{"topic": "material", "question": "Which one?", "why": ""}]}}})
    ids = {(i.get("type") or i["id"][0]): i["id"] for k in ("items", "views", "questions") for i in r[k]}
    assert r["views"][0]["state"] == "accepted" and r["views"][0]["changes"] == ["views: front, top"]
    r = approval.decide(out, {ids["geometric"]: {"state": "accepted", "value": "0.25"}, ids["Q"]: {"answer": "Steel S355"}})
    o = approval.apply(r, man["options"])
    assert o["general_tolerance"] == "" and approval.pending(r, man)
    assert o["parts"]["P001"] == dict(plan={"views": ["front", "top"]}, material="Steel S355", tolerances=[{k: v for k, v in POSITION.items() if k != "reason"} | dict(value=0.25)])
    Options.from_dict(o)
    r = approval.decide(out, {ids["geometric"]: {"state": "rejected"}, ids["V"]: {"state": "rejected"}, ids["general"]: {"state": "accepted"}})
    o = approval.apply(r, o)
    assert o["general_tolerance"] == "m" and o["parts"] == {"P001": {"material": "Steel S355"}}
    for wrong in ({"T99": {"state": "accepted"}}, {ids["geometric"]: {"state": "yes"}}, {ids["geometric"]: {"state": "accepted", "value": "99"}}, {ids["general"]: "accepted"}):
        with pytest.raises(ValueError):
            approval.decide(out, wrong)


def test_a_second_review_keeps_what_was_decided(out):
    sug = lambda v: {"parts": {"P001": {"tolerances": [POSITION | dict(value=v)]}}}
    r, _ = approval.suggest(out, sug(0.2))
    first = r["items"][0]["id"]
    approval.decide(out, {first: {"state": "accepted"}})
    r, _ = approval.suggest(out, sug(0.2))
    assert [(i["id"], i["state"]) for i in r["items"]] == [(first, "accepted")]
    r, _ = approval.suggest(out, sug(0.1))
    zone = lambda r: [t["value"] for t in approval.apply(r, approval.manifest(out)["options"])["parts"]["P001"]["tolerances"]]
    new = next(i["id"] for i in r["items"] if i["value"] == 0.1)
    assert zone(r) == [0.2]                               # an open suggestion does not push out an accepted one
    r = approval.decide(out, {new: {"state": "accepted"}})
    assert zone(r) == [0.1] and {i["id"]: i["state"] for i in r["items"]} == {first: "rejected", new: "accepted"}


def test_what_a_fit_leads_to():
    ring, bore = dict(part="P9", name="BALL BEARING 6206", diameter=30, bearing=True), dict(part="P2", name="END COVER", diameter=30, bearing=False)
    say = lambda f, v, mate, sizes={}: approval.effect(dict(feature=f, type="size", value=v), dict(fits=mate), sizes)
    assert "0.002 to 0.025 mm of interference" in say("shaft:x:30", "k6", ring) and "ball bearing 6206" in say("shaft:x:30", "k6", ring)
    assert "0.007 to 0.041 mm of play" in say("hole:z:30", "H7", bore, {("P2", 30): (-0.007, -0.020, "g6")})
    assert "from 0.015 mm of interference to 0.019 mm of play" in say("hole:z:30", "H7", bore, {("P2", 30): (0.015, 0.002, "k6")})
    assert "no tolerance here yet" in say("hole:z:30", "H7", bore)


def test_plans_from_the_flat_answer():
    a = dict(front="", up="", views=["top", "right", "top"], section=dict(choice="cut", view="right", at=3), datums=[dict(letter="A", on="y", value=-20), dict(letter="B", on="diameter", value=62)],
             details=[dict(view="front", right=1, up=2, radius=5)], add_dims=[dict(axis="x", at=4), dict(axis="x", at=5)], skip_dims=[])
    old = {"notes": ["MASK"], "views": ["front", "left"], "front": "+y", "up": "+z"}
    p = to_plan(a, old)
    assert p == {"front": "+y", "up": "+z", "notes": ["MASK"], "views": ["front", "top", "right"], "section": {"view": "right", "at": 3}, "dims": {"x": [4, 5]},
                 "datums": {"A": {"axis": "y", "at": -20}, "B": {"diameter": 62}}, "details": [{"view": "front", "at": [1, 2], "radius": 5}]}
    Options.from_dict({"parts": {"P1": {"plan": p}}})
    assert to_plan(a | dict(front="-z", up="+y"), old) == {"front": "-z", "up": "+y"}                # the frame turns, so positions would be wrong
    assert to_plan(a | dict(section=dict(choice="none", view="front", at=0)), {})["section"] is False


# ------------------------------------------------------------------- providers
SCHEMA = dict(type="object", properties=dict(n=dict(type="number"), tag=dict(type="string", enum=["a", "b"])), required=["n", "tag"], additionalProperties=False)


def client(fake, kind, monkeypatch, key=KEY):
    if kind == "claude":
        monkeypatch.setitem(providers.PROVIDERS["claude"], "base_url", fake.url)
        return providers.connect("claude", key=key)
    return providers.connect("other", "model-a", key, fake.url + "/v1")


@pytest.mark.parametrize("kind", ["claude", "other"])
def test_both_formats(fake, kind, monkeypatch):
    fake.answer = lambda schema, data: dict(n=1, tag="a")
    ai = client(fake, kind, monkeypatch)
    assert ai.ask("You are.", "{}", [b"\x89PNG"], SCHEMA, "test") == dict(n=1, tag="a")
    path, body = fake.calls[0]
    asked = json.dumps(body)
    assert "iVBORw==" in asked and "temperature" not in body                                        # the picture went along, as base64
    if kind == "claude":
        assert body["model"] == "claude-opus-5-6" and body["output_config"]["format"]["schema"] == SCHEMA and body["fallbacks"] == "default" and body["stream"]
    else:
        assert path == "/v1/chat/completions" and body["response_format"]["json_schema"] == dict(name="test", strict=True, schema=SCHEMA)
    assert (ai.calls, ai.input_tokens, ai.output_tokens) == (1, 100, 10) and "model-a" in " ".join(ai.models())


def test_older_services_and_models_without_eyes(fake, monkeypatch):
    def fault(path, body):
        if "image_url" in json.dumps(body):
            return 400, "this model does not support image input"
        if body.get("response_format"):
            return 400, "response_format is not available"
    fake.fault, fake.answer = fault, lambda schema, data: "Here it is:\n```json\n{\"n\": 2, \"tag\": \"b\"}\n```"
    ai = client(fake, "other", monkeypatch)
    assert ai.ask("S", "Q", [b"x"], SCHEMA, "test") == dict(n=2, tag="b") and ai.blind and ai.level == 2
    n = len(fake.calls)
    ai.ask("S", "Q", [b"x"], SCHEMA, "test")
    assert len(fake.calls) == n + 1                       # what was learnt is remembered


def test_a_wrong_answer_is_asked_again_once(fake, monkeypatch):
    said = iter([dict(n=1), dict(n=1, tag="a"), dict(n="1", tag="a"), "no"])
    fake.answer = lambda schema, data: next(said)
    ai = client(fake, "other", monkeypatch)
    assert ai.ask("S", "Q", [], SCHEMA, "test")["tag"] == "a" and "tag is missing" in json.dumps(fake.calls[1][1])
    with pytest.raises(providers.AIError, match="did not answer in the form"):
        ai.ask("S", "Q", [], SCHEMA, "test")


@pytest.mark.parametrize("kind", ["claude", "other"])
def test_errors_are_plain_and_do_not_show_the_key(fake, kind, monkeypatch):
    with pytest.raises(providers.AIError, match="does not accept this key") as e:
        client(fake, kind, monkeypatch, "sk-wrong-key-1").ask("S", "Q", [], SCHEMA, "t")
    assert "sk-wrong" not in str(e.value) and e.value.stop
    fake.fault = lambda *a: (404, f"no such model {KEY}")
    with pytest.raises(providers.AIError, match="has no model") as e:
        client(fake, kind, monkeypatch).ask("S", "Q", [], SCHEMA, "t")
    assert KEY not in str(e.value)


def test_addresses_and_keys_belong_together(monkeypatch):
    for url in ("http://example.com/v1", "ftp://example.com", "https://a:b@example.com", "example.com", "http://[::1", "https://example.com:v1", "https://example..com", "https://exa\nmple.com", "https://example.com /v1"):
        with pytest.raises(providers.AIError):
            providers.connect("other", "m", "k", url)
    for p in ("claude", "openai", "gemini"):
        with pytest.raises(providers.AIError, match="fixed address"):
            providers.connect(p, "m", "k", "https://example.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "one")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert providers.connect("openai").key == "one" and providers.connect("gemini").key == "" and providers.connect("ollama").key == ""


# ------------------------------------------------------------------ on the page
def post(web, path, body, **kw):
    return web.post(path, json=body, headers=LOCAL, **kw)


def test_a_key_can_only_be_used_at_home(web, job, fake):
    asks = [("get", "/api/ai"), ("post", "/api/ai/models"), ("post", "/api/ai/forget"), ("post", f"/api/jobs/{job['id']}/review"), ("get", f"/api/jobs/{job['id']}/ai")]
    away = TestClient(web.app, base_url=HERE, client=("192.168.1.9", 50000))
    at_home = lambda c, **h: c.get("/api/meta", headers=h).json()["at_home"]
    assert at_home(web) and not at_home(web, Host="evil.example") and not at_home(away)                 # elsewhere the page does not offer it
    for how, path in asks:
        assert getattr(web, how)(path).status_code == 403                                             # another web page cannot send the header
        assert getattr(web, how)(path, headers=LOCAL | {"Host": "evil.example"}).status_code == 403   # a name that points here
        assert getattr(away, how)(path, headers=LOCAL).status_code == 403                             # another computer
    assert not fake.calls


def test_a_set_from_an_older_version_is_drawn_again_first(web, job, out, tmp_path, fake):
    f = web.app_module.DATA / job["id"] / "out" / "manifest.json"
    new = f.read_text(encoding="utf-8")
    old = json.loads(new)                                 # as version 1.1.0 wrote it before there was a review
    old["options"].pop("general_tolerance")
    for s in old["sheets"]:
        s.pop("features", None), s.pop("tolerances", None)
    for p in old["parts"]:
        p.pop("category"), p.pop("size"), p.pop("finish")
    for g in (f, out / "manifest.json"):
        g.write_text(json.dumps(old), encoding="utf-8")
    try:
        j = web.get(f"/api/jobs/{job['id']}").json()
        assert j["outdated"] and j["state"] == "done" and j["result"]["sheets"]                       # the drawings can still be used
        for r in (web.get(f"/api/jobs/{job['id']}/ai", headers=LOCAL),
                  web.post(f"/api/jobs/{job['id']}/review", headers=LOCAL, json=dict(provider="other", model="model-a", base_url=fake.url + "/v1")),
                  web.post(f"/api/jobs/{job['id']}/decide", json={}), web.post(f"/api/jobs/{job['id']}/apply")):
            assert r.status_code == 409 and "older version" in r.json()["detail"] and "Draw it again" in r.json()["detail"]
    finally:
        f.write_text(new, encoding="utf-8")
    assert not fake.calls and not web.get(f"/api/jobs/{job['id']}").json()["outdated"] and Options.from_dict(old["options"])
    for call in (lambda: approval.brief(out), lambda: approval.brief(out, "P001"), lambda: approval.suggest(out, {"parts": {}})):
        with pytest.raises(ValueError, match="older version"):
            call()
    b = subprocess.run([sys.executable, "-m", "mechdraw", "brief", str(out)], cwd=ROOT, capture_output=True, encoding="utf-8")
    assert b.returncode == 2 and "older version" in b.stderr and "Traceback" not in b.stderr


def test_the_review_from_the_page(web, job, fake):
    url, jid, d = fake.url + "/v1", job["id"], web.app_module.DATA / job["id"]
    ways = web.get(f"/api/jobs/{jid}/ai", headers=LOCAL).json()
    assert [p["id"] for p in ways["programs"] + ways["providers"]] == [*PROGRAMS, *(k for k in providers.PROVIDERS if k not in PROGRAMS)]
    assert web.get("/api/ai", headers=LOCAL).json() == {k: v for k, v in ways.items() if k != "review"}                # known before anything is drawn
    assert ways["review"]["requests"] == [6, 12] and ways["review"]["one"] == [4, 7] and str(ROOT) in ways["review"]["commands"][0]["text"]
    assert (ROOT / ".claude/skills/cad-drawings/SKILL.md").is_file() and "## Review for approval" in (ROOT / ".claude/skills/cad-drawings/SKILL.md").read_text(encoding="utf-8")
    r = post(web, "/api/ai/models", dict(provider="other", key="sk-wrong-key-1", base_url=url))
    assert r.status_code == 422 and "sk-wrong" not in r.text
    r = post(web, "/api/ai/models", dict(provider="other", key=KEY, base_url=url, remember=True))
    assert r.json() == dict(models=["model-a", "model-b"], default="", key="typed")
    from mechdraw.web import keys
    if os.name == "posix":
        assert stat.S_IMODE(keys.file().stat().st_mode) == 0o600
    assert keys.find("other", "https://elsewhere.example/v1") == ("", "") and keys.find("other", url)[0] == KEY

    assert post(web, f"/api/jobs/{jid}/review", dict(provider="other", model="", base_url=url)).status_code == 422
    assert post(web, f"/api/jobs/{jid}/review", dict(provider="other", model="model-a", base_url=url, note="600 rpm")).status_code == 202
    assert post(web, f"/api/jobs/{jid}/review", dict(provider="other", model="model-a", base_url=url)).status_code == 409
    j = wait(web, jid, "done")
    assert not j["error"] and j["review"]["by"].endswith("model-a") and not j["review"]["pending"] and all("600 rpm" in json.dumps(b) for _, b in fake.calls)
    assert "back" in next(s for s in j["result"]["sheets"] if s["part"] == "P002")["views"]           # the new view is drawn
    assert not any(s["tolerances"] for s in j["result"]["sheets"]) and not j["options"]["general_tolerance"]
    assert not [f for f in d.rglob("*") if f.is_file() and KEY.encode() in f.read_bytes()] and KEY not in json.dumps(j)

    general, place = (next(i["id"] for i in j["review"]["items"] if i["type"] == t) for t in ("general", "geometric"))
    r = web.post(f"/api/jobs/{jid}/decide", json={general: {"state": "accepted"}, place: {"state": "accepted"}, j["review"]["views"][0]["id"]: {"state": "rejected"}})
    assert r.json()["pending"] and web.post(f"/api/jobs/{jid}/decide", json={"T99": {"state": "accepted"}}).status_code == 422
    assert web.post(f"/api/jobs/{jid}/apply").status_code == 202
    j = wait(web, jid, "done")
    assert not j["review"]["pending"] and j["options"]["general_tolerance"] == "m" and j["result"]["summary"]["errors"] == 0
    assert [t["text"] for s in j["result"]["sheets"] for t in s["tolerances"]] == ["│⌖│Ø0.2│A│"]
    assert "back" not in next(s for s in j["result"]["sheets"] if s["part"] == "P002")["views"]
    assert post(web, "/api/ai/forget", dict(provider="other", base_url=url)).status_code == 204 and not keys.file().exists()


def test_a_wish_for_the_rebuild_test_goes_with_every_drawing_of_the_set(web, another, monkeypatch):
    got = []
    monkeypatch.setattr(web.app_module, "start", lambda jid, kind, ai=None: got.append((kind, ai["wish"])))
    for path in ("draw", "apply"):
        ask = lambda **kw: web.post(f"/api/jobs/{another}/{path}?rebuild_by=codex&rebuild_model=gpt-a", json={}, **kw).status_code
        assert ask() == 403 and ask(headers=LOCAL) == 202
    assert got == [("draw", dict(provider="codex", model="gpt-a", base_url=""))] * 2


def test_a_review_that_fails_or_stops_leaves_the_drawings(web, job, fake):
    url, jid = fake.url + "/v1", job["id"]
    wait(web, jid, "done")
    assert post(web, f"/api/jobs/{jid}/review", dict(provider="other", model="model-z", base_url=url)).status_code == 202
    j = wait(web, jid, "done")
    assert "does not accept this key" in j["error"] and j["result"]["sheets"]                         # the key was forgotten above
    assert post(web, f"/api/jobs/{jid}/review", dict(provider="other", model="model-z", base_url=url)).status_code == 202
    j = web.post(f"/api/jobs/{jid}/cancel").json()
    assert j["state"] == "done" and j["result"]["sheets"]


# ---------------------------------------------------------------- with a plan
@SCRIPTS
def test_a_plan_that_runs_out_in_the_middle(web, another, monkeypatch):
    """What is finished counts, and the rest is done later, without a key all the way."""
    ask = lambda **b: post(web, f"/api/jobs/{another}/review", dict(provider="codex") | b)
    assert ask(parts="P001,P099").status_code == 422
    monkeypatch.setenv("FAKE_LIMIT", "P002")
    assert ask().status_code == 202
    j = wait(web, another, "done")
    r = j["review"]
    assert not j["error"] and r["left"] == ["P002"] and r["stopped"].startswith("You've hit your usage limit") and not r["problems"]
    of = lambda r, pid: [(i["id"], i["text"], i["state"]) for i in r["items"] if i["part"] == pid]
    first = of(r, "P001")
    assert first and not of(r, "P002")
    monkeypatch.delenv("FAKE_LIMIT")
    assert ask(parts="P002").status_code == 202
    j = wait(web, another, "done")
    r = j["review"]
    assert not j["error"] and r["left"] == [] and not r["stopped"] and r["by"] == "Codex" and r["usage"]["requests"] >= 5
    assert of(r, "P001") == first and not of(r, "P002")   # the last check has removed the only one of this run. What was there before is not its business
    assert "P002" in [q["part"] for q in r["questions"]] and [v["part"] for v in r["views"]] == ["P002"]
    assert "back" in next(s for s in j["result"]["sheets"] if s["part"] == "P002")["views"]           # the new view is drawn, a tolerance is not
    assert {i["state"] for i in r["items"]} == {"proposed"} and not any(s["tolerances"] for s in j["result"]["sheets"])


@SCRIPTS
def test_a_review_of_one_part_with_claude_code(web, another, monkeypatch):
    ask = lambda **b: post(web, f"/api/jobs/{another}/review", dict(provider="claude-code", parts="P001") | b)
    monkeypatch.setenv("FAKE_SIGNED_IN", "no")
    KNOWN.clear()
    r = ask()
    assert r.status_code == 409 and "Type claude in a terminal" in r.json()["detail"] and web.get(f"/api/jobs/{another}").json()["state"] == "done"
    monkeypatch.delenv("FAKE_SIGNED_IN")
    KNOWN.clear()
    assert ask(model="opus").status_code == 202
    j = wait(web, another, "done")
    r = j["review"]
    assert not j["error"] and r["by"] == "Claude Code, opus" and r["left"] == [] and {i["part"] for i in r["items"]} <= {"", "P001"} and r["usage"]["requests"] == 4


# --------------------------------------------------------------- the agents, and the command line
def test_what_does_not_fit_goes_back_once(out, fake, tmp_path):
    def reply(schema, data):
        a = answer(schema, data)
        if "tolerances" in schema["properties"] and len(asked) < 9:
            asked.append(1)
            a["tolerances"] = [dict(feature=f["id"], type="size", symbol="", value="k6", datums=[], reason="Wrong letter for a hole", confidence="low")
                               for f in data["sheet"]["features"] if f["kind"] == "hole"] + a["tolerances"]
        return a | (dict(verdict="good") if "verdict" in a else {})
    asked, options = [], tmp_path / "options.json"
    fake.answer = reply
    options.write_text(json.dumps(approval.manifest(out)["options"]), encoding="utf-8")
    ai = providers.connect("other", "model-a", KEY, fake.url + "/v1")
    r = Review(ai, ROOT / "examples" / "bracket_vise.step", out, options, parts=["P001"]).run()
    assert len(asked) == 2 and "These suggestions cannot be used" in json.dumps(fake.calls[-2][1])
    assert [p for p in r["problems"] if "capital letters" in p] and "k6" not in json.dumps(r["items"]) and any(i["type"] == "geometric" for i in r["items"])
    assert r["usage"]["requests"] == ai.calls == 5 and not r["views"]


def test_the_command_line(out, tmp_path):
    run = lambda *a, **kw: subprocess.run([sys.executable, "-m", "mechdraw", *map(str, a)], cwd=ROOT, capture_output=True, encoding="utf-8", **kw)
    b = run("brief", out, "P001")
    d = json.loads(b.stdout)                              # one document, so that a tool can read it
    assert b.returncode == 0 and "hole:x:8.5" in [f["id"] for f in d["features"]] and "position" in d["choices"]["geometric"]["symbols"]
    assert {p["id"] for p in json.loads(run("brief", out).stdout)["parts"]} >= {"P001", "P002"}
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"parts": {"P001": {"tolerances": [POSITION, POSITION | dict(feature="hole:x:7")]}}}), encoding="utf-8")
    s = run("suggest", out, f, "--by", "Agent")
    assert s.returncode == 1 and "position 0.2 to A" in s.stdout and "Left out" in s.stdout and "Nothing of this is on a drawing yet" in s.stdout
    a = run("approve", out, "T1=0.25")
    assert a.returncode == 0 and json.loads((out / "options.json").read_text(encoding="utf-8"))["parts"]["P001"]["tolerances"][0]["value"] == 0.25
    assert run("approve", out, "T7").returncode == 2 and run("brief", tmp_path).returncode == 2
    r = run("review", "examples/bracket_vise.step", "-o", out, "--provider", "openai", env={k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"})
    assert r.returncode == 2 and "Enter an API key for OpenAI first, or choose Claude Code or Codex" in r.stderr
