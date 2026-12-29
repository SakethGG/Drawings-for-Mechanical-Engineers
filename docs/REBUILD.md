# Rebuild test

A drawing is complete when somebody who has never seen the part can make it. The rebuild test tries that:

1. **A reader gets one sheet and nothing else**: pictures of it and the words printed on it. No model, no list of features, no volume.
2. **The reader writes steps**: this outline from 0 to 14, this hole at that place. Every number in a step must be printed on the sheet, or be a sum of printed
   numbers such as `96/2` or `62-14`. The program refuses all others, so nothing can be assumed unnoticed.
3. **The program builds the steps** and compares the solid with the model: volume, and the distance between the two surfaces.
4. **The same part, or not.** If not, the result names the places: "The hole Ø9 along z at x 12, y 12: it was built 1 mm away".

The reader can be an AI model, through your Claude or ChatGPT plan or with an API key, an agent in a terminal, or a person.

## What the result means

| Result | Meaning |
| --- | --- |
| Same part | The sizes on this sheet are complete and fit the model. One reading that gets there proves it |
| Differs | A size is missing, is hard to find, or the reader made a mistake. Look at the named places on the sheet |
| Cannot be built | The reader found too little to build a solid. The numbers and steps that failed are listed |
| Sheet has changed | It was drawn again with another content since. Test it again |

**Volume alone is not enough.** A hole on the wrong side leaves the volume as it is. So the surfaces must agree too, everywhere, within 0.03 mm plus four times what
rounding to the printed digits can hide: 0.05 mm on a sheet with two decimals. The volume may differ by what rounding can add up to over the surface.

**What it does not prove.** Nothing about tolerances, material, finish or whether the design is right. Only detail sheets are tested, not the assembly drawing.
A competent person still reviews and signs each sheet.

Some differences are allowed, because a drawing cannot or need not tell: which side the reader calls the front, where zero lies, and the diameter that a CAD model shows for a
tapped hole, which can be anything between the core and the outside of the thread. A mirror image is not allowed.

A sheet with the note "Limited-dimension drawing" leaves shapes to the CAD model and says so. It cannot pass.

## On the web page

**Before you draw:** turn on "Let an AI agent rebuild the parts", right above "Generate drawings". Choose who does it, and see how many requests it can take. The test then starts
by itself as soon as the set is drawn, and the sheets are shown with their results. You may close the page in the meantime. While the switch is off, no AI is used. The page
remembers your choice for the next file. If the agent cannot be used, you get the drawings all the same, and the reason.

**When a set is drawn:** open the tab **Rebuild test** next to the sheets.

- **With your Claude or ChatGPT plan**: no API key. Install Claude Code or Codex and sign in once, see [`CHAT.md`](CHAT.md). Then choose who does it and start.
- **With an API key**: choose the service and the model, start.
- **In a terminal**: "Prepare the sheets" writes them into a folder outside of the project, where the tool finds nothing else about the parts. Paste the command, wait until
  the page says that parts have been built, and press "Compare with the model".

"Do this after every drawing, before the sheets are shown" is the same switch as the one above "Generate drawings". It also holds when the AI review or the chat has the whole set
drawn again. Sheets that passed and have not changed are not tested again. The way through a terminal cannot start by itself.

Each thumbnail then shows "Same part" or "Differs". The [AI review](AI_REVIEW.md) gets the differences and can change the views.

## On the command line

```bash
python -m mechdraw rebuild FILE.step -o OUT --provider codex           # with your ChatGPT plan. With a Claude plan: claude-code
python -m mechdraw rebuild FILE.step -o OUT --provider claude          # key from ANTHROPIC_API_KEY. Other providers as for `review`
python -m mechdraw rebuild FILE.step -o OUT --part P003 --part P004    # only these
python -m mechdraw rebuild FILE.step -o OUT --hand-out DIR             # no model: one folder for each part, for a reader of your own
python -m mechdraw try DIR/P003                                        # for the reader: builds recipe.json, draws it as mine.png, says nothing about the real part
python -m mechdraw rebuild FILE.step -o OUT --hand-in DIR --by "NAME"  # compares what came back
python -m mechdraw rebuild FILE.step -o OUT --show                     # the results again
```

Exit codes: `0` every sheet gave the same part, `1` at least one did not or has not been tested, `2` the test could not run.

## How an AI model reads

`mechdraw/ai/rebuilder.py` runs one conversation for each sheet. After an answer the model hears only what somebody with the sheet alone could find out: which number is not
printed, which step cannot be built, and pictures of its own solid. It can correct itself up to four times. It never hears how large the part really is or
where it was wrong. If the result differs from the model, a second reading starts from nothing. If that one differs too, the better of the two is shown.
A set with *n* made parts takes 2*n* to 10*n* requests. Pictures of the detail sheets and the words on them go to the service, the STEP file does not.

With a plan or a key the model has no tools, so it sees nothing but the sheet. An agent in a terminal can open files, so there the test rests on its honesty: the task
forbids it to look for the model. Give it the folder and nothing else.

## The steps

`TASK.md` in each folder explains them, with an example. In short: `op` is add, cut, keep, round or bevel; `shape` is extrude, revolve or hole; `copies` repeats a shape in a
circle, a line or a mirror; `turn` inclines it. Free are 0, 90, 180 and 360, and the 2 in a half. Results are kept in `OUT/rebuild.json`.
