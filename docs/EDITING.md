# Editing a drawing

A finished set can be changed on the web page itself. No other drawing program is needed. Open a set, choose the sheet, and press **Edit drawings**.

**The shape of the part and the numbers come from the 3D model. Everything around them is yours.**

| You want to | How |
| --- | --- |
| Move a size, a note, a balloon, a hole tag, a datum, a title, the notes | Drag it, or select it and use the arrow keys (0.5 mm on paper, with Shift 5 mm) |
| Move a view | Drag its outline. Views that are lined up with the front view stay in line with it |
| Take something off | Select it and press Delete. The panel lists what was taken off and puts it back |
| Write words around a number | Select the size: text before and after it, a tolerance, brackets for a reference size |
| Reword a note at a leader or the list of notes | Select it and type |
| Add a size | **Dimension**: click two corners, centres or edges, then the place of the size. Hold Shift to measure along a slope |
| Add a diameter or a radius | **Ø / R**: click a circle or an arc |
| Add an angle | **Angle**: click two straight edges |
| Add a note with an arrow, text, a centre line | **Note**, **Text**, **Centre line** |
| Change the title block, the names, the materials | Click the title block or the parts list. This holds for every sheet of the set |
| Add a revision | Click the revision table. The last row gives the letter in the title block |
| Choose other views, another scale, another section | **Views and scale**, with nothing selected. Only this sheet is drawn again |

Keys: `V` select, `D` dimension, `R` Ø / R, `A` angle, `N` note, `T` text, `C` centre line, `Esc` back, `Ctrl` or `Cmd` + `Z` undo, + `S` save.

Until you save, the changes are only on the page. The small pictures at the side show which sheets wait. **Save changes** writes the PDF, DXF, SVG,
PNG and ZIP files again.

## What cannot be changed here

- **The outline of the part.** There are no free lines. A drawing that shows another shape than the model leads to a wrong part. Change the model and draw again.
- **The number of a size.** It is measured on the model. That is also why a new size only starts at corners, centres and edges of the drawn part.
  A wrong number means a wrong model.
- **Item numbers and quantities.** They come from the assembly.

## The checks go on

The panel shows the check report of the sheet while you work. Some rules are only for what is done by hand:

| Rule | Meaning |
| --- | --- |
| `taken-off` | You took a size off. The sheet does not say it any more. The report names it, so that it is not forgotten |
| `reworded` | The text of a callout or note was rewritten, and a number of the model is no longer in it |
| `dimension-on-outline` | A dimension line lies on an outline of the part, or closer to it than 3 mm |
| `edit-lost` | After the sheet was drawn again, a change no longer finds its place. Do it again, or forget it |

A tolerance that you type counts as accepted by you: nobody else has to approve it. Nothing calculates it either, so check it yourself.

The rebuild test ([`REBUILD.md`](REBUILD.md)) belongs to the sheet as it was. After a change its result is marked as out of date.

## When the set is drawn again

Your changes are kept. They are stored by the name of the mark and its place on the part, not by its place on the paper, so they hold when the scale or the views
change. One that finds no place is reported as `edit-lost`. It is never dropped without a word.

A set that was drawn before Mechdraw had the editor lacks the data for it. The page says so and offers to draw it again with the same options.

## On the command line

```bash
python -m mechdraw edit OUT                          # what was changed by hand
python -m mechdraw edit OUT --changes edits.json     # write the set again with these changes
python -m mechdraw draw FILE.step -o OUT --only P003 --keep     # draw one sheet of a finished set again
```

The set keeps two files for this: `sheets.json.gz` holds the sheets as the program made them, `edits.json` what a person has changed.

```json
{
  "sheets": {
    "P001": {
      "changes": {
        "front/dim:x:-50:50": {"move": [0, -6], "before": "2X"},
        "notes": {"lines": ["THREADS INFERRED FROM MATING FASTENERS. CONFIRM BEFORE RELEASE", "PAINT AFTER MACHINING"]}
      },
      "added": [
        {"id": "new:1", "kind": "text", "view": "", "at": [130, 60], "lines": ["THIS SIDE UP"]}
      ]
    },
    "P003": {
      "changes": {"front/axis:48:-5.5:48:5.5": {"gone": true}}
    }
  }
}
```

Lengths are millimetres on paper. The key of a sheet is the id of its part, or `assembly` and `exploded`. **This file belongs to the person.** An agent changes a sheet through the plan
([`PLAN_OVERRIDES.md`](PLAN_OVERRIDES.md)) and touches `edits.json` only when the person has asked for that very change.
