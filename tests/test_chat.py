"""The chat panel, with scripts in the place of Claude Code and Codex, and the real tool server."""
import asyncio
import importlib
import json
import os
import shutil
import sys
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from conftest import commands, stand_ins
from mechdraw import children
from mechdraw.standards import Options
from mechdraw.web import assistant, tools

HERE = {"X-Mechdraw": "1"}
BOTH = pytest.mark.parametrize("who", ["claude-code", "codex"])


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    where = tmp_path_factory.mktemp("chat")
    stand_ins(where, mp)
    around = dict(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="outer", CLAUDE_CODE_OAUTH_TOKEN="t", CODEX_THREAD_ID="outer", CODEX_HOME=where / "codex-home", ANTHROPIC_API_KEY="k", CODEX_API_KEY="k", OPENAI_API_KEY="k")
    for k, v in dict(MECHDRAW_DATA=where / "jobs", XDG_CONFIG_HOME=where / "conf", **around).items():
        mp.setenv(k, str(v))
    import mechdraw.web.app as app
    importlib.reload(app)
    with TestClient(app.app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000), headers=HERE) as c:
        c.module, c.data = app, where / "jobs"
        yield c
    app.programs.KNOWN.clear()
    mp.undo()


def until(web, jid, limit=120):
    end = time.time() + limit
    while time.time() < end:
        j = web.get(f"/api/jobs/{jid}").json()
        if j["state"] in ("ready", "done", "failed"):
            assert j["state"] != "failed" and not j["error"], j["error"]
            return j
        time.sleep(0.1)
    raise AssertionError("still running")


@pytest.fixture(scope="module")
def first(web):
    j = web.post("/api/jobs", data={"example": "bracket_vise"}).json()
    until(web, j["id"])
    web.post(f"/api/jobs/{j['id']}/draw", json={"exploded_sheet": False, "assembly_sheet": False, "parts": {}})
    return until(web, j["id"])


@pytest.fixture
def job(web, first):
    """A set of its own for each test."""
    jid = f"{time.time_ns():016d}"[-16:]
    shutil.copytree(web.data / first["id"], web.data / jid, ignore=shutil.ignore_patterns("chat"))
    f = web.data / jid / "job.json"
    f.write_text(json.dumps(json.loads(f.read_text()) | {"id": jid}))
    yield jid
    web.delete(f"/api/jobs/{jid}")


def say(web, jid, text, who="claude-code", limit=90, page=1, model=""):
    r = web.post(f"/api/jobs/{jid}/chat", json=dict(text=text, page=page, who=who, model=model))
    assert r.status_code == 202, r.text
    end = time.time() + limit
    while time.time() < end:
        c = web.get(f"/api/jobs/{jid}/chat").json()
        if not c["busy"]:
            return c["items"]
        time.sleep(0.05)
    raise AssertionError("no answer")


def seen(web, jid, what="seen"):
    return json.loads((web.data / jid / "chat" / f"{what}.json").read_text())


@BOTH
def test_a_message_and_its_answer(web, job, who):
    items = say(web, job, "CALL overview\nCALL look {\"sheet\": 1, \"zone\": \"A1-B2\"}\nSAY All sheets are **fine**.", who)
    assert [i["kind"] for i in items] == ["you", "step", "step", "said"]
    assert items[2]["text"] == "Looks at sheet 1, zone A1-B2"
    assert items[-1]["text"] == "All sheets are **fine**."
    s = seen(web, job)
    assert "Open on the page: sheet 1" in s["text"] and s["which"] in who and ("from a script" in s["prompt"]) == (who == "codex")
    # how the person signs in goes along. What another program has set for its own children does not, and neither does a key: it would be charged instead of the plan
    assert {"CLAUDE_CODE_OAUTH_TOKEN", "CODEX_HOME"} <= set(s["env"]) and not {"CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"} & set(s["env"])
    assert ("ANTHROPIC_API_KEY" in s["env"], "CODEX_API_KEY" in s["env"]) == ((False, True) if who == "claude-code" else (True, False))
    said = seen(web, job, "answers")
    assert [a["error"] for a in said] == [False, False] and said[1]["text"].startswith("PICTURE") and "material is not specified" in said[1]["text"]


def test_claude_gets_only_the_tools_of_mechdraw(web, job):
    say(web, job, "SAY yes")
    a = seen(web, job)["args"]
    after = lambda k: a[a.index(k) + 1]
    assert "--model" not in a and after("--tools") == "" and after("--setting-sources") == "" and after("--allowedTools") == "mcp__mechdraw" and after("--permission-prompts") == "none"
    assert {"--strict-mcp-config", "--disable-slash-commands"} <= set(a) and "--resume" not in a
    say(web, job, "SAY again", model="opus")
    a = seen(web, job)["args"]
    assert after("--resume") == "s1" and after("--model") == "opus"


def test_codex_gets_only_the_tools_of_mechdraw(web, job):
    say(web, job, "SAY yes", "codex")
    a = seen(web, job)["args"]
    on = dict(a[n + 1].split("=", 1) for n, q in enumerate(a) if q == "-c")
    assert {"--ignore-user-config", "--ignore-rules"} <= set(a) and on["sandbox_mode"] == '"read-only"' and on["approval_policy"] == '"never"' and "model" not in on
    assert {on[f"features.{f}"] for f in ("shell_tool", "unified_exec", "apps", "plugins", "hooks", "browser_use", "computer_use")} == {"false"} and on["web_search"] == '"disabled"'
    assert [k for k in on if k.startswith("mcp_servers")] == ["mcp_servers.mechdraw"] and "required" in on["mcp_servers.mechdraw"] and "resume" not in a
    say(web, job, "SAY again", "codex", model="gpt-a")
    a = seen(web, job)["args"]
    assert a[:2] == ["exec", "resume"] and a[-2:] == ["s1", "-"] and 'model="gpt-a"' in a


def test_codex_is_stopped_when_it_does_something_else(web, job):
    items = say(web, job, "RUN rm -rf /\nSLEEP 20\nSAY Done", "codex", limit=10)
    assert [i["kind"] for i in items] == ["you", "error"] and "tried to run a command" in items[-1]["text"]


def test_nothing_about_the_account_is_told(web, job):
    c = web.get(f"/api/jobs/{job}/chat").json()
    claude, codex = c["programs"]
    assert (claude["id"], claude["installed"], claude["signed_in"], claude["by_plan"]) == ("claude-code", True, True, True) and "opus" in [m["id"] for m in claude["models"]]
    assert (codex["id"], codex["signed_in"], codex["by_plan"], codex["models"]) == ("codex", True, True, [dict(id="gpt-a", name="GPT A"), dict(id="gpt-b", name="GPT B")])
    assert "somebody" not in json.dumps(c)


def test_the_other_program_goes_on(web, job):
    say(web, job, "SAY It has two holes")
    items = say(web, job, "SAY Then I go on", "codex")
    s = seen(web, job)
    assert [i["kind"] for i in items] == ["you", "said", "note", "you", "said"] and items[2]["text"] == "Codex answers from here on"
    assert "You: It has two holes" in s["text"] and "Person: SAY It has two holes" in s["text"] and "resume" not in s["args"]
    say(web, job, "SAY Again", "codex")
    s = seen(web, job)
    assert "resume" in s["args"] and "conversation so far" not in s["text"] and web.get(f"/api/jobs/{job}/chat").json()["who"] == "codex"
    assert say(web, job, "SAY Back")[-3]["text"] == "Claude Code answers from here on" and "--resume" not in seen(web, job)["args"]


def test_a_conversation_from_before_there_was_a_choice(web, job):
    f = web.data / job / "chat" / "chat.json"
    f.parent.mkdir()
    f.write_text(json.dumps(dict(session="s9", items=[dict(kind="you", text="Hello"), dict(kind="claude", text="Good morning")])))
    c = web.get(f"/api/jobs/{job}/chat?quiet=true").json()
    assert c["who"] == "claude-code" and [i["kind"] for i in c["items"]] == ["you", "said"]
    assert [i["kind"] for i in say(web, job, "SAY yes")] == ["you", "said", "you", "said"]
    a = seen(web, job)["args"]
    assert a[a.index("--resume") + 1] == "s9"


def first_part(web, jid):
    return json.loads((web.data / jid / "out" / "manifest.json").read_text())["sheets"][0]["part"]


def tried(part, change):
    return "CALL try_change " + json.dumps(dict(part=part, change=change))


def proposed(title, change):
    return "CALL propose " + json.dumps(dict(title=title, reason="Easier to read", change=change))


@BOTH
def test_a_view_is_tried_proposed_accepted_and_drawn(web, job, who):
    man, part = web.data / job / "out" / "manifest.json", first_part(web, job)
    before, plan = man.read_bytes(), {"views": ["top", "left"]}
    change = dict(parts={part: dict(plan=plan)})
    items = say(web, job, "\n".join([tried(part, change), 'CALL look {"trial": true, "zone": "A1-B3"}', proposed("More views", change)]), who)
    facts = json.loads(seen(web, job, "answers")[0]["text"].removesuffix(" PICTURE"))
    assert facts["errors"] == dict(before=0, now=0) and "left" in facts["views"] and seen(web, job, "answers")[1]["text"].startswith("PICTURE")
    [card] = [i for i in items if i["kind"] == "change"]
    assert card["state"] == "open" and card["picture"] and card["part"] == part and "views: front, top, left" in card["lines"][0]
    assert man.read_bytes() == before                    # nothing has changed yet
    picture = web.get(f"/api/jobs/{job}/chat/{card['id']}.png")
    assert picture.content[:4] == b"\x89PNG" and picture.headers["cache-control"] == "no-store"                 # the next conversation has a C1 too
    assert web.post(f"/api/jobs/{job}/chat/{card['id']}", json={"accept": True}).status_code == 202
    j = until(web, job)
    assert "left" in j["result"]["sheets"][0]["views"] and j["options"]["parts"][part]["plan"] == plan
    assert web.get(f"/api/jobs/{job}/chat").json()["items"][-1]["state"] == "accepted"
    assert web.post(f"/api/jobs/{job}/chat/{card['id']}", json={"accept": True}).status_code == 409
    say(web, job, "SAY good")
    assert "card C1 (More views) was accepted" in seen(web, job)["text"]
    say(web, job, "SAY good")
    assert "C1" not in seen(web, job)["text"]            # told once


def test_a_material_draws_the_whole_set_and_a_rejected_change_nothing(web, job):
    part = first_part(web, job)
    c = lambda m: proposed("Material", dict(parts={part: dict(material=m)}))
    one, two = [i for i in say(web, job, c("BRASS") + "\n" + c("BRONZE")) if i["kind"] == "change"]
    assert "material: empty → BRASS" in one["lines"][0] and one["part"] == "" and not one["picture"]
    assert web.post(f"/api/jobs/{job}/chat/{two['id']}", json={"accept": False}).json()["state"] == "done"
    assert web.post(f"/api/jobs/{job}/chat/{one['id']}", json={"accept": True}).status_code == 202
    j = until(web, job)
    assert j["options"]["parts"][part]["material"] == "BRASS"
    assert [i["state"] for i in web.get(f"/api/jobs/{job}/chat").json()["items"] if i["kind"] == "change"] == ["accepted", "rejected"]


def test_an_accepted_change_takes_the_wish_for_a_rebuild_test_along(web, job, monkeypatch):
    card, got = say(web, job, proposed("Material", dict(parts={first_part(web, job): dict(material="BRASS")})))[-1]["id"], []
    monkeypatch.setattr(web.module, "start", lambda jid, kind, ai=None: got.append((kind, ai)))
    assert web.post(f"/api/jobs/{job}/chat/{card}?rebuild_by=codex", json={"accept": True}).status_code == 202
    assert got == [("draw", dict(card=card, wish=dict(provider="codex", model="", base_url="")))]


def test_an_answer_is_saved_before_it_counts_as_finished(web, job, monkeypatch):
    """The page may ask at any moment, also while the conversation is being saved. Told too early that nobody is writing, it read the file from before and missed the last card."""
    a, busy = web.module.assistant, []
    store = a.store

    def save(d, chat):
        busy.append(a.shown(job, d, False)["busy"])      # what the page would be told now
        store(d, chat)
    monkeypatch.setattr(a, "store", save)
    assert say(web, job, proposed("Material", dict(parts={first_part(web, job): dict(material="BRASS")})))[-1]["kind"] == "change"
    assert len(busy) > 2 and all(busy[1:])               # the first time is before the program starts


@pytest.mark.parametrize("who, name", [("claude-code", "Claude"), ("codex", "Codex")])
def test_a_tolerance_waits_in_the_review(web, job, who, name):
    j = web.get(f"/api/jobs/{job}").json()
    row = j["result"]["sheets"][0]
    hole = next(f["id"] for s in j["result"]["sheets"] for f in s["features"] if s["page"] == row["page"] and f["kind"] == "hole")
    given = dict(suggestions=dict(parts={row["part"]: dict(tolerances=[dict(feature=hole, type="size", value="H7", reason="A pin sits here")])}))
    say(web, job, "CALL suggest " + json.dumps(given), who)
    j = web.get(f"/api/jobs/{job}").json()
    assert [(i["value"], i["state"]) for i in j["review"]["items"]] == [("H7", "proposed")] and j["review"]["by"] == name
    assert not (j["options"]["parts"].get(row["part"]) or {}).get("tolerances")


@pytest.mark.parametrize("change, why", [
    (dict(options=dict(general_tolerance="m")), "accepts it in the tab"), (dict(parts=dict(P001=dict(tolerances=[]))), "accepts them in the tab"),
    (dict(options=dict(approved_by="Somebody")), "person"), (dict(options=dict(parts=dict(P001=dict(tolerances=[])))), "Parts belong"),
    (dict(parts=dict(P999=dict(name="X"))), "no part"), (dict(options=dict(colour="red")), "Unknown option"), (dict(options={}), "already"), (dict(tolerances={}), "looks like")])
def test_what_a_change_may_not_hold(change, why):
    with pytest.raises(ValueError, match=why):
        tools.merged(Options().to_dict(), change, dict(parts=[dict(id="P001", name="A")]))


def test_a_change_is_described_from_its_values():
    man, old = dict(parts=[dict(id="P001", name="SHAFT")]), Options().to_dict()
    new = tools.merged(old, dict(options=dict(sheet="A2"), parts=dict(P001=dict(plan=dict(notes=["ALL SIZES ±0.1"], scale="1:2")))), man)
    assert tools.described(old, new, man) == ["sheet: A3 → A2", "SHAFT: scale 1:2", "SHAFT: 1 note(s)", "SHAFT: note: ALL SIZES ±0.1"]
    back = tools.merged(new, dict(parts=dict(P001=dict(plan=dict(notes=None, scale=None)))), man)
    assert "plan" not in back["parts"]["P001"]
    named = tools.merged(old, dict(parts=dict(P001=dict(name="DRIVE SHAFT", material="BRASS"))), man)
    assert tools.described(old, named, man) == ["SHAFT: name: SHAFT → DRIVE SHAFT", "SHAFT: material: empty → BRASS"]
    assert tools.described(named, tools.merged(named, dict(parts=dict(P001=dict(material=None))), man), man) == ["SHAFT: material: BRASS → automatic again"]


def test_a_plan_has_to_be_tried_before_it_is_proposed(web, job):
    """A plan can fail, and the page has no form to take it back."""
    a, b = [s["part"] for s in json.loads((web.data / job / "out" / "manifest.json").read_text())["sheets"]][:2]
    one, other = dict(parts={a: dict(plan=dict(views=["top"]))}), dict(parts={a: dict(plan=dict(views=["top"], scale="1:5"))})
    both = dict(parts={a: dict(plan=dict(views=["top"])), b: dict(plan=dict(views=["top"]))})
    wrong = dict(parts={a: dict(plan=dict(datums=dict(A=dict(axis="z", at=987.0))))})
    items = say(web, job, "\n".join([proposed("Not tried", one), tried(a, one), proposed("Something else", other), proposed("Two sheets", both), tried(b, one), proposed("Seen on the wrong sheet", one),
                                     tried(a, wrong), proposed("It failed", wrong), tried(a, one), proposed("Right", one)]))
    assert [i["title"] for i in items if i["kind"] == "change"] == ["Right"]
    said = seen(web, job, "answers")
    assert [q["error"] for q in said] == [True, False, True, True, False, True, True, True, False, False]
    assert "try_change first" in said[0]["text"] and "one card for the plan of each part" in said[3]["text"] and "could not be drawn" in said[6]["text"]


def test_a_trial_shows_what_was_changed_by_hand(web, job):
    """Otherwise the picture on the card promises another sheet than the one that is drawn."""
    from mechdraw import edit
    out = web.data / job / "out"
    part = json.loads((out / "manifest.json").read_text())["sheets"][1]["part"]                # small enough for 3:1
    by_hand = dict(changes={}, added=[dict(id="new:1", kind="text", view="", at=[120, 60], lines=["WRITTEN BY HAND"])])
    edit.save(out, dict(edit.load(out), sheets={part: edit.check(by_hand)}))
    say(web, job, tried(part, dict(parts={part: dict(plan=dict(views=["top"], scale="3:1"))})))
    assert "ISO 5455 does not recommend it" in seen(web, job, "answers")[0]["text"]
    trial = json.loads((web.data / job / "chat" / "try" / "manifest.json").read_text())
    assert "WRITTEN BY HAND" in [w[0] for w in trial["sheets"][0]["words"]]


def test_a_change_whose_drawing_was_stopped(web, job):
    part, a = first_part(web, job), web.module.assistant
    card = say(web, job, proposed("Material", dict(parts={part: dict(material="BRASS")})))[-1]
    state = lambda: [i["state"] for i in web.get(f"/api/jobs/{job}/chat").json()["items"] if i["kind"] == "change"]
    a.mark(web.data / job, card["id"], "drawing")
    assert state() == ["open"]                           # nothing is running, so it can be accepted again
    f = web.data / job / "out" / "manifest.json"
    man = json.loads(f.read_text())
    man["options"]["parts"][part] = dict(material="BRASS")
    f.write_text(json.dumps(man))
    a.mark(web.data / job, card["id"], "drawing")
    assert state() == ["accepted"]                       # drawn with it in another way since


def test_a_closed_panel_does_not_start_a_program(web, job, monkeypatch):
    monkeypatch.setattr(web.module.programs, "ready", lambda *a: pytest.fail("A program was started"))
    c = web.get(f"/api/jobs/{job}/chat?quiet=true").json()
    assert c == dict(programs=None, items=[], busy=False, now="", who="")


def test_a_set_that_is_talked_about_is_kept(web, job):
    d = web.data / job
    for f in (d / "job.json", d / "out" / "manifest.json"):
        os.utime(f, (1000, 1000))
    assert web.module.when(d) == 1000
    say(web, job, "SAY yes")
    assert web.module.when(d) > time.time() - 60


def test_a_large_set_is_told_in_short():
    """Every answer counts towards the plan of the person."""
    parts = [dict(id=f"P{n:03}", name=f"PART {n}", qty=1, material="", next_to=["A NEIGHBOUR"] * 6, **({"sheet": n} if n % 2 else {})) for n in range(400)]
    find = [dict(sheet=f"X-{n:03}", level="warning", rule="material" if n % 2 else "title-block", message=f"Something about sheet {n}") for n in range(400)]
    small = tools.lean(dict(parts=parts[:3], sheets=[], findings=find[:3]))
    assert len(small["findings"]) == 3 and small["parts"][0]["next_to"]
    d = tools.lean(dict(parts=parts, sheets=[dict(page=n, number=f"X-{n:03}", part=f"P{n:03}") for n in range(400)] + [dict(page=401, number="X-000")], findings=find))
    assert [(g["rule"], g["count"], len(g["sheets"])) for g in d["findings"]] == [("title-block", 200, 200), ("material", 200, 200)]
    assert len(d["sheets"]) == 1 and len(d["parts"]) == 200 and "PART 2" in d["parts that are bought, only their names"] and len(json.dumps(d)) < 30_000


@BOTH
def test_stop_ends_the_trial_drawing_too(web, job, who):
    part = first_part(web, job)
    web.post(f"/api/jobs/{job}/chat", json=dict(text=tried(part, dict(parts={part: dict(plan=dict(views=["top", "left"]))})), page=1, who=who))
    here = lambda: [q for q in commands() if job in q and "mechdraw" in q]
    end = time.time() + 20
    while not any(" draw " in q for q in here()) and time.time() < end:
        time.sleep(0.05)
    assert any(" draw " in q for q in here())
    c = web.post(f"/api/jobs/{job}/chat/stop").json()
    assert not c["busy"] and c["items"][-1] == dict(kind="note", text="Stopped")
    time.sleep(0.5)
    assert not here()


@pytest.mark.skipif(os.name == "nt", reason="There everything ends at once")
def test_stop_waits_for_what_the_tools_have_to_end(tmp_path):
    """The program is gone at once, its tools need a moment."""
    tool = "import signal, sys, time\nsignal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.4), open('ended', 'w').close(), sys.exit()))\nopen('ready', 'w').close()\ntime.sleep(20)"
    program = f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {tool!r}])\ntime.sleep(20)"

    async def go():
        p = children.hold(await asyncio.create_subprocess_exec(sys.executable, "-c", program, cwd=tmp_path, **children.apart()))
        while not (tmp_path / "ready").exists():
            await asyncio.sleep(0.02)
        assert children.left(p)
        await assistant.Turn.end(SimpleNamespace(process=p))
        assert (tmp_path / "ended").exists() and not children.left(p)
    asyncio.run(go())


@pytest.mark.parametrize("who, sign_in, update", [("claude-code", "Type claude in a terminal", "claude update"), ("codex", "Type codex login in a terminal", "codex update")])
def test_trouble_is_told(web, job, monkeypatch, who, sign_in, update):
    tell = lambda text: say(web, job, text, who)
    assert tell("FAIL You have reached your limit")[-1] == dict(kind="error", text="You have reached your limit")
    assert sign_in in tell("FAIL Not logged in · Please run /login")[-1]["text"]
    assert update in tell("OLD")[-1]["text"]
    items = tell("BLIND\nSLEEP 3\nSAY I have not seen anything")
    assert [i["kind"] for i in items[-2:]] == ["you", "error"] and "did not start" in items[-1]["text"]         # and no answer
    assert tell("LOST\nSAY Here again")[-1]["text"] == "Here again"                      # the program has deleted its copy: it is told what was said
    assert "Person: FAIL You have reached" in seen(web, job)["text"]
    state = lambda: next(p for p in web.get(f"/api/jobs/{job}/chat?check=true").json()["programs"] if p["id"] == who)
    monkeypatch.setenv("FAKE_SIGNED_IN", "no")
    assert not state()["signed_in"]
    r = web.post(f"/api/jobs/{job}/chat", json=dict(text="Hello", who=who))
    assert r.status_code == 409 and sign_in in r.json()["detail"]
    monkeypatch.setenv(web.module.PROGRAMS[who]["env"], "/nowhere/program")
    assert not state()["installed"]
    r = web.post(f"/api/jobs/{job}/chat", json=dict(text="Hello", who=who))
    assert r.status_code == 409 and "is not installed" in r.json()["detail"]
    web.module.programs.KNOWN.clear()


def test_one_thing_at_a_time(web, job):
    """A review and an answer would both file suggestions into the same set."""
    assert web.post(f"/api/jobs/{job}/chat", json=dict(text="SLEEP 30\nSAY Done", page=1)).status_code == 202
    for path, body in (("chat", dict(text="Hello")), ("review", dict(provider="codex")), ("rebuild", dict(provider="claude-code"))):
        r = web.post(f"/api/jobs/{job}/{path}", json=body)
        assert r.status_code == 409 and "still being written" in r.json()["detail"], path
    assert web.get(f"/api/jobs/{job}").json()["state"] == "done"
    assert not web.post(f"/api/jobs/{job}/chat/stop").json()["busy"]


def test_a_new_conversation_and_wrong_requests(web, job):
    say(web, job, "SAY one")
    assert web.delete(f"/api/jobs/{job}/chat").json()["items"] == [] and not (web.data / job / "chat").exists()
    for body in ({"text": ""}, {"text": "x" * 9000}, {"text": 5}, [], {"text": "Hello", "who": "claude"}):
        assert web.post(f"/api/jobs/{job}/chat", json=body).status_code == 422
    assert web.post(f"/api/jobs/{job}/chat", json={"text": "Hello", "model": "--resume"}).status_code == 409
    assert web.post(f"/api/jobs/{job}/chat/C7", json={"accept": True}).status_code == 409
    assert web.post(f"/api/jobs/{job}/chat/C7", json={"accept": "yes"}).status_code == 422
    assert web.get(f"/api/jobs/{job}/chat/C7.png").status_code == 404


def test_only_this_computer(web, job):
    for method, path in (("get", "chat"), ("post", "chat"), ("delete", "chat"), ("post", "chat/stop"), ("post", "chat/C1")):
        assert getattr(web, method)(f"/api/jobs/{job}/{path}", headers={"X-Mechdraw": "0"}).status_code == 403


@pytest.mark.parametrize("held", [False, True], ids=["", "that holds the folder"])
def test_deleting_a_job_ends_its_chat(web, job, held, monkeypatch):
    if held:                                             # Windows refuses to delete the folder in which a program works
        real = web.module.take_away
        monkeypatch.setattr(web.module, "take_away", lambda p: None if p.name == job else real(p))
    web.post(f"/api/jobs/{job}/chat", json=dict(text="SLEEP 30", page=1))
    web.delete(f"/api/jobs/{job}")
    end = time.time() + 10
    while job in web.module.assistant.WORKING and time.time() < end:
        time.sleep(0.05)
    assert job not in web.module.assistant.WORKING and not (web.data / job).exists()
