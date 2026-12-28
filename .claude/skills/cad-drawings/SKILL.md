---
name: cad-drawings
description: Make, change, check or review engineering drawings from a CAD assembly (STEP file) with mechdraw. Use it for drawing sets, detail sheets, views, sections, datums, dimensions, tolerances, fits, and for "Review for approval" of a set on the Mechdraw web page.
---

# Drawings from a STEP file

You run the generator, look at every sheet and correct its plan. You choose; the program calculates sizes and limits from
the model and the ISO tables. [`AGENTS.md`](../../../AGENTS.md) has the rules that are never broken.

On this machine `python` below means `.venv/bin/python` (Windows: `.venv\Scripts\python`). No `.venv` yet? See "Set up" in `AGENTS.md`.

## Make a set

1. `python -m mechdraw inspect FILE.step`. Read names, quantities, sizes, make or buy. Correct wrong ones in the options (`parts.<id>`).
2. Write `options.json` with what the person told you: sheet, standard, projection, units, company, materials, finishes. Leave the rest out and
   ask for it at the end. Keys: [`docs/OPTIONS.md`](../../../docs/OPTIONS.md).
3. `python -m mechdraw draw FILE.step -o OUT -c options.json`. In the background when there are many parts.
4. Look at **every** page: `python -m mechdraw look OUT 3`, then open the PNG. Zoom with `--zone A1-C4` until you can read the numbers.
5. Judge each sheet with [`docs/REVIEW_CHECKLIST.md`](../../../docs/REVIEW_CHECKLIST.md). To change views, section, datums, scale or a single dimension, set
   `parts.<id>.plan` ([`docs/PLAN_OVERRIDES.md`](../../../docs/PLAN_OVERRIDES.md)) and try it with `--only <id>` in a scratch folder. Never edit a drawing file.
   `python -m mechdraw edit OUT` shows what the person has changed by hand. Keep it: draw into the same folder, so that these changes are put back.
6. Repeat until `python -m mechdraw check OUT` reports 0 errors and you can explain each warning.
7. Do the "Rebuild test" below for the detail sheets.
8. Do "Review for approval" below, if the person wants tolerances.
9. Hand over: the combined PDF, the ZIP, what the rebuild test showed, and a short list of what the person has to decide.

## Rebuild test

It shows whether the sheets say enough: a reader who knows only a sheet builds the part again, and the program compares volume and shape with the model.

1. `python -m mechdraw rebuild FILE.step -o OUT --hand-out DIR`, with a folder outside of the project. Each part gets a folder with pictures of its sheet and a `TASK.md`.
2. The reader has to be blind. If you can start agents that begin without your context, give each of them one folder and nothing else. If you read yourself, use only the
   files in that folder. **Take no number from the model, `manifest.json`, `brief` or your memory of them.** A size that the sheet does not give goes into `missing`.
3. `python -m mechdraw rebuild FILE.step -o OUT --hand-in DIR --by "YOUR NAME"`.
4. For each sheet that differs, look at the places that the result names. If the size is there and was misread, read the sheet again from the start. If it is absent or hard to
   find, change the plan of the part, draw again, and test the new sheet. Do not correct a reading with what the comparison told you: then it proves nothing.
5. Tell the person which sheets passed and which did not. A sheet with the note about limited dimensions cannot pass: say so.

Details: [`docs/REBUILD.md`](../../../docs/REBUILD.md).

## Review for approval

You suggest, the person decides. **Never accept anything for the person**, neither with `approve` nor by writing `tolerances` or
`general_tolerance` into the options yourself, unless they named the suggestion and said yes.

When the task names a folder of the web page (`data/<job>/out`), the person decides there. Then do not draw into that folder and do not run
`approve`. Try views in a scratch folder with a copy of the options.

1. **Understand the assembly.** `python -m mechdraw brief OUT` lists parts, neighbours and findings. Look at page 1. What does it do? What turns, slides,
   locates, seals, carries load? Which ring of each bearing turns with the load?
2. **Views.** Look at every detail sheet as the person who has to make the part. Change a plan only when a reader gains from it. Draw it with
   `--only`, look at it, and keep it only when it has no more errors and no more entries in `no_size` than before.
3. **Tolerances.** `python -m mechdraw brief OUT P003` lists the features of a part with their ids, what each one touches, and the choices. Few and
   justified: seats of bearings, fits, keyways, positions of screw holes, faces that parts are bolted to, shoulders and coaxial seats. All other sizes
   fall under the general tolerance. Threads get none. The datums of a position are first the face that the holes go into, then those that hold them
   in both directions across their axis. When you change the views or datums of a part, take ids and datum letters from the sheet
   with the new plan, and hand in the views first.
4. **Questions.** What only the person knows and what changes a drawing: load, speed, material, finish, masking, marking, bought parts without a clear name.
5. **File it.** Write a JSON file and run `python -m mechdraw suggest OUT suggestions.json --by "YOUR NAME"`. Correct what it refuses and run it again: decisions
   that were made in the meantime stay.
6. **Read the effects** that it prints, such as "0.002 to 0.025 mm of interference". Do they say what you intended? Do both sides of each joint belong together?
7. **Tell the person** in a few sentences what matters most and where to decide: on the page (tab "AI review"), or in the chat. In the chat, show
   `python -m mechdraw approve OUT` and wait for their answer. Then run `python -m mechdraw approve OUT T1 T4=k5 --reject T7 --answer Q2="STEEL C45"`,
   draw again with the options file that it names, and look at the changed sheets.

```json
{
  "summary": "A shaft runs in two ball bearings and carries a pulley at its free end.",
  "general": {"value": "m", "reason": "Usual for machined parts", "confidence": "high"},
  "parts": {
    "P003": {
      "role": "Shaft, turns with the inner rings",
      "plan": {"skip_dims": {"x": [44]}}, "plan_reason": "The keyway is located from the shoulder already",
      "tolerances": [
        {"feature": "shaft:x:30", "type": "size", "value": "k6", "reason": "Seat of the inner rings, which turn against the load", "confidence": "high"},
        {"feature": "shaft:x:30", "type": "geometric", "symbol": "cylindricity", "value": 0.005, "reason": "The ring takes the form of its seat", "confidence": "medium"},
        {"feature": "face:x:20:+", "type": "geometric", "symbol": "runout", "value": 0.02, "datums": ["A"], "reason": "The bearing stands against it", "confidence": "medium"},
        {"feature": "shaft:x:30", "type": "roughness", "value": 0.8, "reason": "Bearing seat", "confidence": "high"}
      ],
      "questions": [{"topic": "material", "question": "Which steel is the shaft made of?", "why": "It is not in the CAD file"}]
    }
  },
  "questions": [{"topic": "function", "question": "Does the load turn with the shaft or stand still?", "why": "It decides which ring needs the tight fit"}]
}
```

All keys are optional except `feature`, `type`, `value` and `reason` of a tolerance and `plan_reason` of a plan. `plan` is the complete plan of the part:
what you leave out is automatic. Details: [`docs/AI_REVIEW.md`](../../../docs/AI_REVIEW.md).
