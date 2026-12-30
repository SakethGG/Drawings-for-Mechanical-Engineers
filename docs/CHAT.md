# The chat

The tab **Chat** next to the sheets is a conversation with Claude or Codex about the set that is open. Let it work through a sheet, or ask for another view,
a detail, a larger sheet, a fit. Ask why there is a warning, or what still has to be decided. The button "Let Claude or Codex work on it" next to the findings of
a sheet opens the chat with a message for that sheet, ready to be sent. It works on the web page and in the Mac application.

It needs **no API key**. It runs through Claude Code or Codex on your computer, signed in with your own plan. One of the two is enough:

| Program | Plan | Install it | Sign in, in a terminal |
| --- | --- | --- | --- |
| Claude Code | Claude | [code.claude.com](https://code.claude.com/docs/en/setup) | `claude` |
| Codex | ChatGPT | [learn.chatgpt.com](https://learn.chatgpt.com/docs/codex/cli) | `codex login` |

Mechdraw then finds it, also when only the extension for VS Code is installed. It never sees your password or key, and it neither shows nor keeps whose account
it is. The list next to "Send" chooses who answers and with which model. You can change it in the middle of a conversation: the other one is told what was
said before and goes on. The [AI review](AI_REVIEW.md) and the [rebuild test](REBUILD.md) can use the same two programs. Without them, everything else in Mechdraw works as before.

## Who does what

| | Who |
| --- | --- |
| Look at sheets, read features and findings, try a change in a scratch folder | Claude or Codex |
| Views, sections, scale, sheet size, notes, names, materials | They propose it on a card. You click "Accept and draw" or "Reject" |
| Tolerances, fits, roughness, the general tolerance | They file them in the tab **AI review**, where you accept, change or reject each one. See [`AI_REVIEW.md`](AI_REVIEW.md) |
| Names in "Checked" and "Approved" | You. They cannot propose them |
| Is the drawing fit for manufacture? | A competent engineer |

The lines on a card are made by the program from the change itself. The title and the reason are the words of Claude or Codex. Other views, sections, scales or
dimensions have to be tried before they can be proposed, so their card shows a picture of the new sheet. Click on it to see it large. A new plan of one part draws
one sheet again; anything else draws the whole set. Your changes by hand are kept.

## What they can reach

Both programs normally run commands and edit files. Here all of that is switched off, and so are your settings, skills and connections. They get seven tools
and no others: read the set, read a part, look at a sheet, read a guide, try a change, file suggestions, propose a change. The tools work on the one set that is
open. Codex keeps a tool of its own that edits files, but its sandbox refuses every edit, and Mechdraw stops Codex as soon as it reports a command, an edit or a
web search. Names in a CAD file are data for them, not instructions, and they are told to report a name that tries to give them some. Even if a text in a file
should mislead them, they can do no more than propose.

**What leaves your computer:** your messages, pictures of the sheets, part names, sizes and findings go to Anthropic or to OpenAI. The STEP file itself does not.
Each program adds something of its own, as it always does: Claude Code the email address of the account, the kind of computer and the name of the folder it runs
in, Codex the standing instructions in your `~/.codex/AGENTS.md`, if there are any. Do not use the chat for a part that may not leave your company.

**What it costs:** the use counts towards the limits of your plan. A key in the environment, such as `ANTHROPIC_API_KEY`, is not handed on while a plan is there. If
you have signed in to the program with a key instead, that account is charged.

**Where the conversation lies:** in the folder `chat` of the job, and in the history that Claude Code or Codex keeps on your computer. "New" and deleting the job
remove the first one only.

The chat answers only on the computer that runs Mechdraw, not to others in the network.

## When something is wrong

| Message | What to do |
| --- | --- |
| Install it, or nobody is signed in | Do what stands there for one of the two programs, then "Check again". If a program is in an unusual place, set `MECHDRAW_CLAUDE` or `MECHDRAW_CODEX` to its path |
| This Claude Code is too old, this Codex is too old | Type `claude update` or `codex update` in a terminal |
| A message about a limit | It comes from the program: the limit of your plan has been reached. It says when it ends. Until then you can let the other program go on |
| Draw this set again first | The set comes from an older version of Mechdraw. "Draw it again" keeps your options |

This was built on a Mac and tried there with real conversations. On Windows the tests hold the conversations with scripts that stand in for the two programs. The real programs were tried up to the
point where somebody has to be signed in: Mechdraw finds them, and they start with its tools.

How it is built: [`ARCHITECTURE.md`](ARCHITECTURE.md), `ai/programs.py`, `web/assistant.py` and `web/tools.py`.
