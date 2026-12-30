"""Claude Code and Codex: how they are found, started and asked. Scripts stand in for both, see fake_programs.py."""
import json
import os
import shutil
from pathlib import Path

import pytest
from conftest import BY_NPM, stand_ins

from mechdraw.ai import programs, providers

BOTH = pytest.mark.parametrize("who", ["claude-code", "codex"])
SCHEMA = dict(type="object", properties=dict(verdict=dict(type="string", enum=["good", "change"], description='<1 & "2" | 3^4, 50 % of %PATH% (5)!')), required=["verdict"], additionalProperties=False)
QUESTION = json.dumps(dict(sheet=dict(part=dict(id="P001")), already_tried=[]))
KEYS = dict(ANTHROPIC_API_KEY="key-a", ANTHROPIC_AUTH_TOKEN="key-b", CODEX_API_KEY="key-c")


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    """Both programs, and what they were given in the questions so far."""
    stand_ins(tmp_path, monkeypatch)
    log = tmp_path / "log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    for k, v in KEYS.items():
        monkeypatch.setenv(k, v)
    yield lambda: [json.loads(line) for line in log.read_text().splitlines()]
    programs.KNOWN.clear()


@BOTH
def test_a_question_with_pictures(fakes, who):
    ai = providers.connect(who)
    assert ai.ask("You check drawings.", QUESTION, [b"\x89PNG 1", b"\x89PNG 2"], SCHEMA, "test")["verdict"] == "good"
    s, = fakes()
    assert s["pictures"] == 2 and s["prompt"] == "You check drawings." and s["text"] == QUESTION and s["schema"] == SCHEMA and not s["model"]
    assert s["files"] == (["prompt.txt"] if who == "claude-code" else ["1.png", "2.png", "prompt.txt", "schema.json"])                 # nothing else lies around it
    assert (ai.calls, ai.input_tokens, ai.output_tokens) == (1, 100, 10) and ai.who == programs.PROGRAMS[who]["name"]
    assert ai.by == ("Claude Code, claude-test-1" if who == "claude-code" else "Codex")
    assert "mechdraw" not in json.dumps([a for a in s["args"] if "prompt.txt" not in a])          # no tools here
    ai = providers.connect(who, "model-x")
    ai.ask("S", QUESTION, [], SCHEMA, "test")
    assert fakes()[1]["model"] == "model-x" and fakes()[1]["pictures"] == 0 and ai.by.endswith("model-x") and len(ai.models()) > 1


@BOTH
def test_an_older_program_is_asked_in_a_simpler_way(fakes, who, monkeypatch):
    monkeypatch.setenv("FAKE_OLD", "yes")
    ai = providers.connect(who)
    for n in (2, 3):                                      # what was learnt is remembered
        assert ai.ask("S", QUESTION, [b"\x89PNG"], SCHEMA, "test")["verdict"] == "good" and len(fakes()) == n and fakes()[-1]["pictures"] == 1
    assert "matches this schema, and nothing else" in fakes()[-1]["text"]


@BOTH
def test_a_plan_that_is_used_up_stops_everything(fakes, who, monkeypatch):
    monkeypatch.setenv("FAKE_LIMIT", "P001")
    with pytest.raises(providers.AIError, match="^You've hit your usage limit") as e:
        providers.connect(who).ask("S", QUESTION, [], SCHEMA, "test")
    assert e.value.stop


def test_an_answer_of_codex_does_not_count_when_it_did_something_else(fakes, monkeypatch):
    monkeypatch.setenv("FAKE_RUN", "yes")
    with pytest.raises(providers.AIError, match="tried to run a command") as e:
        providers.connect("codex").ask("S", QUESTION, [], SCHEMA, "test")
    assert e.value.stop


@pytest.mark.parametrize("who, others", [("claude-code", ["CODEX_API_KEY"]), ("codex", ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"])])
def test_a_key_is_charged_only_when_there_is_no_plan(fakes, who, others, monkeypatch):
    keys = lambda: [k for k in fakes()[-1]["env"] if k in KEYS]
    ask = lambda: providers.connect(who).ask("S", QUESTION, [], SCHEMA, "test")
    ask()
    assert programs.ready(who)["by_plan"] and keys() == others
    monkeypatch.setenv("FAKE_PLAN", "no")
    programs.KNOWN.clear()
    ask()
    assert not programs.ready(who)["by_plan"] and keys() == sorted(KEYS)


@pytest.mark.parametrize("who, folder", [("claude-code", "anthropic.claude-code-{}-win32-x64/resources/native-binary"), ("codex", "openai.chatgpt-{}/bin/windows-x86_64")] if os.name == "nt" else
                         [("claude-code", "anthropic.claude-code-{}-darwin-arm64/resources/native-binary"), ("codex", "openai.chatgpt-{}/bin/macos-aarch64")])
def test_the_copy_in_the_extension_for_vs_code_is_found(who, folder, tmp_path, monkeypatch):
    name = programs.PROGRAMS[who]["file"]
    if any(shutil.which(name, path=d) for d in ("/opt/homebrew/bin", "/usr/local/bin")):
        pytest.skip("the program itself is installed here for all users")
    monkeypatch.delenv(programs.PROGRAMS[who]["env"])
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert programs.find(who) == ""
    for version in ("2.1.9", "2.1.10", "1.30.2"):
        d = tmp_path / ".vscode" / "extensions" / folder.format(version)
        d.mkdir(parents=True)
        exe = d / (f"{name}.exe" if os.name == "nt" else name)
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
    assert "2.1.10" in programs.find(who)                 # the newest one


@pytest.mark.parametrize("line, words", [
    ('"%dp0%\\in\\claude.exe"   %*', ["in/claude.exe"]),
    (BY_NPM[1].format("in\\claude.js"), ["node", "in/claude.js"]),
    ('@IF EXIST "%~dp0\\node.exe" (\n  "%~dp0\\node.exe"  "%~dp0\\..\\far\\claude.mjs" %*\n) ELSE (\n  node  "%~dp0\\..\\far\\claude.mjs" %*\n)', ["node", "../far/claude.mjs"]),         # from pnpm
    ('"%dp0%\\in\\gone.exe"   %*', ["claude.cmd"]),
    ("volta run claude %*", ["claude.cmd"])])
def test_what_stands_in_a_command_file_is_started_without_it(line, words, tmp_path, monkeypatch):
    here, ending = tmp_path / "Tom & Jerry", ".exe" if os.name == "nt" else ""
    for f in ("claude.cmd", "node" + ending, "in/claude.exe", "in/claude.js", "../far/claude.mjs"):
        (here / f).parent.mkdir(parents=True, exist_ok=True)
        (here / f).write_text(BY_NPM[0].format(line))
        (here / f).chmod(0o755)
    monkeypatch.setenv("MECHDRAW_CLAUDE", str(here / "claude.cmd"))
    assert [w.lower() for w in programs.start("claude-code")] == [str(here.joinpath(*(w + ending if w == "node" else w).split("/"))).lower() for w in words]


@pytest.mark.parametrize("text, says, stop", [
    ('{"error": {"message": "You\'ve hit your usage limit. Try again at 3 PM."}}', "You've hit your usage limit. Try again at 3 PM.", True),
    ('{"detail": "The model gpt-z is not supported when using Codex with a ChatGPT account."}', "The model gpt-z is not supported when using Codex with a ChatGPT account.", True),
    ("unexpected status 401 Unauthorized: Missing bearer", "Codex is not signed in. Type codex login in a terminal", True),
    ("error: unexpected argument '--ephemeral' found\n\nUsage: codex", "This Codex is too old. Type codex update", True),
    ("Something\nwarning: x\nThe server is busy", "The server is busy", False),
    ("", "Codex ended without an answer.", False)])
def test_what_goes_wrong_is_told_in_plain_words(text, says, stop):
    e = programs.trouble("codex", text, log=True)
    assert str(e).startswith(says) and e.stop == stop


@BOTH
def test_who_cannot_be_asked_says_why(fakes, who, monkeypatch):
    with pytest.raises(providers.AIError, match="not the name of a model"):
        providers.connect(who, "--dangerous")
    with pytest.raises(providers.AIError, match="fixed address"):
        providers.connect(who, base_url="https://example.com/v1")
    monkeypatch.setenv("FAKE_SIGNED_IN", "no")
    programs.KNOWN.clear()
    with pytest.raises(providers.AIError, match="is not signed in. Type") as e:
        providers.connect(who)
    assert e.value.stop
    monkeypatch.setenv(programs.PROGRAMS[who]["env"], str(Path(os.sep, "nowhere", "program")))
    programs.KNOWN.clear()
    with pytest.raises(providers.AIError, match="is not installed on this computer"):
        providers.connect(who)
