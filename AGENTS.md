# Guide for agents

This repository turns a CAD assembly (STEP file) into a complete set of engineering drawings: an assembly
drawing, exploded views with balloons, a parts list, and one dimensioned detail sheet for every made part.
The generator plans and draws. **Your job is to run it, look at every sheet, and correct the plan until each
sheet is right.**

Read in this order:

1. This file.
2. [`.claude/skills/cad-drawings/SKILL.md`](.claude/skills/cad-drawings/SKILL.md): the job, step by step.
3. [`docs/DRAFTING_RULES.md`](docs/DRAFTING_RULES.md): what a correct drawing looks like and which rules are checked by code.
4. When a sheet needs a different view, section, datum or scale, or one dimension more or less: [`docs/PLAN_OVERRIDES.md`](docs/PLAN_OVERRIDES.md).

## Set up

```bash
python3 -m venv .venv && . .venv/bin/activate      # Windows: py -3.13 -m venv .venv, then .venv\Scripts\activate
pip install -r requirements.txt                    # on a bare Linux server also: apt-get install libgl1
python -m mechdraw draw examples/bearing_unit.step -o out/bearing    # about 20 seconds; should end with 0 errors
```

Python 3.11 to 3.14 works, 3.15 does not yet. `Start-Windows.bat`, `Start-Mac.command` and `start.py` are for people: they make
the same `.venv` and open the web page. If `.venv` is there already, use it. No Docker is needed.

## Commands

| Command | Use |
| --- | --- |
| `python -m mechdraw inspect FILE.step` | JSON list of parts: id, name, quantity, make or buy, size. Always run this first |
| `python -m mechdraw draw FILE.step -o OUT -c options.json` | Draw the whole set |
| `python -m mechdraw draw … --only P003` | Redraw one detail sheet while you tune its plan. Use a separate `-o` folder: it holds only that sheet. With `--keep` it is replaced in a finished set, and the others stay |
| `python -m mechdraw check OUT` | Print the check report again |
| `python -m mechdraw look OUT 4 --zone B2-D5` | Save a zoomed picture of part of a sheet, so that you can read it |
| `python -m mechdraw rebuild FILE.step -o OUT` | Proof of the detail sheets: a reader who sees only a sheet builds the part again, and the result is compared with the model. See [`docs/REBUILD.md`](docs/REBUILD.md) |
| `python -m mechdraw try FOLDER` | For that reader: build `recipe.json` and draw it |
| `python -m mechdraw edit OUT` | What a person has changed by hand on the web page. See [`docs/EDITING.md`](docs/EDITING.md) |
| `python -m mechdraw brief OUT [P003]` | What you need to know to choose views and tolerances: parts, features with their ids, neighbours, choices |
| `python -m mechdraw suggest OUT FILE` | File your suggestions. They are checked and wait for the person. Nothing is printed by this |
| `python -m mechdraw approve OUT T1 T4=k5 -c options.json` | Write what **the person** has accepted into the options. Without ids: show the list |
| `python -m mechdraw review FILE.step -o OUT` | The same review by another model: `--provider claude-code` or `codex` with the plan of the person, or a service with a key. See [`docs/AI_REVIEW.md`](docs/AI_REVIEW.md) |
| `python -m mechdraw serve` | Web interface on http://127.0.0.1:8000 |

Exit codes of `draw`: `0` clean, `1` drawn but with errors to fix, `2` could not be drawn (the reason is on the last line).

## Rules that are never broken

1. **Geometry comes from the solid model.** Never type a size that you read from a picture, and never edit an SVG,
   DXF or PDF by hand. If a value is wrong, the plan or the code is wrong.
   `edits.json` in an output folder belongs to the person: it holds what they changed on the page. Leave it alone, unless they ask you for that very change.
2. **No invented facts.** Material, finish, thread class, tolerance and treatment come from the person or from the
   CAD file. If you do not know, leave the field empty and tell the person. The checker lists what is missing.
3. **A tolerance is printed only after the person has accepted it.** Suggest fits, limits, frames and roughness with a reason (`suggest`), and let the
   person decide. Never accept a suggestion for them, and never write `tolerances` or `general_tolerance` into the options on your own. Until then
   the title block says `TOLERANCES: NOT YET ASSIGNED`. See [`docs/AI_REVIEW.md`](docs/AI_REVIEW.md).
4. **Every sheet is looked at before it is delivered**, at a zoom where the numbers can be read. The checker finds
   collisions and gaps. It cannot tell you that a view is unhelpful.
5. **Errors are fixed, not explained away.** Warnings are either fixed or passed on to the person in plain words.
6. **Never promise that a drawing is ready for manufacture.** A competent person reviews and signs it.

## Done means

- `check` reports 0 errors, and you can say why each remaining warning is acceptable.
- You have looked at every page and gone through [`docs/REVIEW_CHECKLIST.md`](docs/REVIEW_CHECKLIST.md).
- Each detail sheet was rebuilt blind and gave the same part, or you have told the person which sheet did not and why.
- Item numbers, quantities and names in the parts list agree with `inspect`.
- The person has the combined PDF, the ZIP with single sheets, and a short list of what they still have to decide
  (materials, finishes, inferred threads, tolerances).

## Changing the code

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) says which file does what. Drafting constants live in
  `mechdraw/standards.py`, not in the layout code.
- Dimensions are made from **recognised features**, never from projected lines. If a dimension is missing, first find
  out whether `features.py` recognises the feature.
- A new drafting rule needs three things: the generator follows it, `mechdraw/qa.py` checks it, and
  `docs/DRAFTING_RULES.md` states it.
- Run geometry-kernel calls that can hang or crash (hidden-line removal, booleans, meshing) through `jobs.run_many`.
- Tests: `pip install -r requirements-dev.txt`, then `python -m pytest -q`. They take several minutes, and fewer with
  `pytest-xdist` and `-n 3 --dist loadfile`. Add a case for every drawing bug you fix.
- After a layout change, redraw both files in `examples/` and look at them. Tests do not see ugliness.
- `tests/readings.py` holds what a person read from the sheets of the examples. When `test_the_sheets_say_enough` fails, a size has gone from
  a sheet: find out why before you touch the reading.
- After a change to `features.py` or `loader.py`, compare a drawing with its model: every feature has a size or is named in
  `no_size`, and every part is at its place.
