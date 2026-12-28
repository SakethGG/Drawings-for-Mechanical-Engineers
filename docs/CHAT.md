# The chat with Claude

The tab **Claude** next to the sheets is a conversation about the set that is open. Ask why there is a warning, what still has to be decided, or for
another view, a detail, a larger sheet, a fit. It works on the web page and in the Mac application.

It runs through **Claude Code on your computer, with your own account**. Install [Claude Code](https://code.claude.com/docs/en/setup), type `claude` in a
terminal and sign in there. Mechdraw then finds it. It never sees your password or key, and it neither shows nor keeps whose account it is.
Without Claude Code, everything else in Mechdraw works as before.

## Who does what

| | Who |
| --- | --- |
| Look at sheets, read features and findings, try a change in a scratch folder | Claude |
| Views, sections, scale, sheet size, notes, names, materials | Claude proposes them on a card. You click "Accept and draw" or "Reject" |
| Tolerances, fits, roughness, the general tolerance | Claude files them in the tab **AI review**, where you accept, change or reject each one. See [`AI_REVIEW.md`](AI_REVIEW.md) |
| Names in "Checked" and "Approved" | You. Claude cannot propose them |
| Is the drawing fit for manufacture? | A competent engineer |

The lines on a card are made by the program from the change itself. The title and the reason are Claude's words. Other views, sections, scales or dimensions
have to be tried before Claude can propose them, so their card shows a picture of the new sheet. Click on it to see it large. A new plan of one part draws one
sheet again; anything else draws the whole set. Your changes by hand are kept.

## What Claude can reach

Claude Code normally runs commands and edits files. Here all of that is switched off, and so are your settings, notes, skills and connections. It gets seven
tools and no others: read the set, read a part, look at a sheet, read a guide, try a change, file suggestions, propose a change. They work on the one set that
is open. Names in a CAD file are data for it, not instructions, and it is told to report a name that tries to give it some. Even if a text in a file should
mislead it, it can do no more than propose.

**What leaves your computer:** your messages, pictures of the sheets, part names, sizes and findings go to Anthropic. The STEP file itself does not. Claude Code also
tells the model the email address of the account, the kind of computer and the name of the folder it runs in, as it always does. The use counts towards the limits of your Claude plan,
or is charged when Claude Code is signed in with an API key. Do not use the chat for a part that may not leave your company.

**Where the conversation lies:** in the folder `chat` of the job, and in the history that Claude Code keeps on your computer. "New conversation" and deleting the job
remove the first one only.

The chat answers only on the computer that runs Mechdraw, not to others in the network.

## When something is wrong

| Message | What to do |
| --- | --- |
| This needs Claude Code | Install it, then "Check again". If it is in an unusual place, set `MECHDRAW_CLAUDE` to its path |
| Sign in to Claude Code first | Type `claude` in a terminal, sign in, then "Check again" |
| This Claude Code is too old | Type `claude update` in a terminal |
| Draw this set again first | The set comes from an older version of Mechdraw. "Draw it again" keeps your options |
| A message about a limit | It comes from Claude Code: the limit of your plan has been reached. It says when it ends |

How it is built: [`ARCHITECTURE.md`](ARCHITECTURE.md), `web/assistant.py` and `web/tools.py`.
