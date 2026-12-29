# AI review

The generator follows rules. It does not know what a machine is for. An AI model can look at the finished sheets and say which view
would help, which bore needs a fit, and what nobody has decided yet. This page says how that works, and what it may and may not do.

**The model suggests. You decide. The program calculates.**

| | Who |
| --- | --- |
| Which feature needs a tolerance, and which class or zone | The model picks it from the lists of the program |
| Sizes, limits (`+0.015/+0.002`), what a fit leads to (`0.002 to 0.025 mm of interference`) | The program, from the 3D model and the tables of ISO 286, ISO 2768 and ISO 492 |
| Views, sections, datums, details | The model changes the plan, the program draws it. A plan with more errors or fewer sizes is undone. You can undo the others |
| Accept, change, reject, answer questions | You |
| Is the drawing fit for manufacture? | A competent engineer |

Nothing is printed as a tolerance before you accept it. The checker makes sure of it: rule `tolerance-not-approved`.

## On the web page

Draw a set and open the tab **AI review** next to the sheets. There are three ways, and all end in the same list.

**With your Claude or ChatGPT plan.** This needs no API key. Install Claude Code or Codex and sign in once, see [`CHAT.md`](CHAT.md). Then choose who does it and with which
model, all parts or only the one on the open sheet, and start. Mechdraw runs the program in the background, without its own tools and settings. When the limit of
your plan is reached on the way, the parts that are finished count, and "Go on with them" does the others later, or at once with the other program.

**With an API key.** Choose the service, paste the key, connect, choose a model, start. Claude, OpenAI and Gemini are built in. "Another service" takes the
address of anything that understands the format of OpenAI's chat completions. Ollama runs a model on your own computer, so nothing leaves it.
The model should be able to read pictures. One that cannot works from the lists of features alone, and does worse.

**In a terminal.** Copy the command for Claude Code or Codex into a terminal, or the text into any other agent that can run commands. There you see each step and can talk
with the agent while it works. Keep the page open: what it finds appears there.

A set that was drawn before Mechdraw had this review lacks the data for it. The tab says so and offers to draw the set again with the same options.

The [chat](CHAT.md) files the tolerances that it suggests in the same list.

Then go through the list, part by part. Each suggestion says what, where, why, and what it leads to. "Draw with my decisions" prints what you have accepted.

## On the command line

```bash
python -m mechdraw review FILE.step -o OUT -c options.json --provider codex                  # with your ChatGPT plan. With a Claude plan: claude-code
python -m mechdraw review FILE.step -o OUT -c options.json --note "600 rpm, light load"      # key from ANTHROPIC_API_KEY
python -m mechdraw review FILE.step -o OUT -c options.json --provider openai                 # lists the models, then add --model NAME
python -m mechdraw approve OUT                                                               # shows the suggestions
python -m mechdraw approve OUT T1 T4=k5 --reject T7 --answer Q2="STEEL C45" -c options.json   # writes your decisions into the options
python -m mechdraw draw FILE.step -o OUT -c options.json
```

`--part P003` reviews one part. It can be repeated.

| Provider | Key in the environment | Address |
| --- | --- | --- |
| `claude-code` | none: Claude Code, signed in with your plan | |
| `codex` | none: Codex, signed in with your plan | |
| `claude` | `ANTHROPIC_API_KEY` | fixed |
| `openai` | `OPENAI_API_KEY` | fixed |
| `gemini` | `GEMINI_API_KEY` | fixed |
| `ollama` | none | `http://localhost:11434/v1/`, or `--base-url` |
| `other` | `MECHDRAW_AI_KEY` | `--base-url` |

`brief OUT [PART]` prints what a model needs to know, `suggest OUT FILE` files what it found. These two are all that an agent needs. The form of the file
is in the [skill](../.claude/skills/cad-drawings/SKILL.md).

If the [rebuild test](REBUILD.md) has run before, the view planner gets what came out of it, sheet by sheet: what was built wrongly and which sizes nobody
found. Changed sheets then have to be tested again.

## What leaves the computer, and what it costs

- Drawing needs no internet. Only a review sends something, and only when you start it: pictures of the sheets (with the title block), names and sizes of
  the parts, the list of features, and your note. The STEP file itself is not sent.
- It goes to the service that you chose and is charged to your account there. With Claude Code or Codex it goes to Anthropic or OpenAI and counts towards the limits of
  your plan. A set with *n* made parts takes 2 + 2*n* to 2 + 5*n* requests. The command line prints the number of tokens at the end.
- Claude Opus 5.6, the default for Claude with an API key, needs an account that allows data to be kept for 30 days. When it declines a request, another Claude
  model answers instead (server-side fallback).
- A key that you type stays in the memory of the server. "Remember" writes it to `~/.config/mechdraw/keys.json` (Windows: `%APPDATA%\mechdraw`), readable for your
  user account only. It is not encrypted. It never reaches a job folder, a log or the browser again, and each key goes to its own service only.
- The review can be started only on the computer that runs the server, also when the page is open to others.

## How a review runs

`mechdraw/ai/agents.py` asks four kinds of questions. Each one gets a picture, facts as JSON and a schema for the answer.

1. **Analyst**: what the assembly does, the role of each part, the fit of each joint, the general tolerance.
2. **View planner**, for each made part: is the sheet good? If not, a new plan. It is drawn and shown to the model again, at most three times.
3. **Tolerancer**, for the same part, on the sheet with the new views. What does not fit the part goes back once.
4. **Checker**: reads all suggestions together, removes contradictions, writes the summary. What an earlier review left, or you have decided, stays.

Three parts are worked on at a time, each from its views to its tolerances, so a review that has to stop early leaves finished parts.

`mechdraw/approval.py` checks each suggestion against the sheet and keeps the list in `OUT/review.json`. Names in a CAD file are treated as data, not as
instructions, and a model can do nothing but fill in the answer: it runs no commands and opens no files. That holds for Claude Code and Codex too: `mechdraw/ai/programs.py`
starts them without tools, in an empty folder, once for each question.
