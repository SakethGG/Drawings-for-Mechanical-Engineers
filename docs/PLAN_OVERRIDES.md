# Correcting the plan of a sheet

The generator plans every detail sheet by itself. When you look at a sheet and disagree, you do not touch the drawing.
You tell the plan what you want, in the options file, under `parts.<part id>.plan`:

```json
{
  "sheet": "A3",
  "parts": {
    "P003": {
      "material": "ALUMINIUM 6061-T6",
      "plan": {
        "front": "+y", "up": "+z",
        "views": ["top", "right"],
        "section": {"view": "right", "at": 12.5},
        "datums": {"A": {"axis": "y", "at": -20}, "B": {"diameter": 62}, "C": {"axis": "x", "at": 0}},
        "scale": "1:2",
        "details": [{"view": "front", "at": [31, 4], "radius": 6, "scale": "5:1"}],
        "dims": {"x": [12.5]}, "skip_dims": {"y": [3.2]},
        "notes": ["MASK THREADS BEFORE ANODISING", {"text": "KEEP FREE OF SCRATCHES", "view": "front", "at": [10, 5]}]
      }
    }
  }
}
```

Every key is optional. What you leave out is still planned automatically.

## Start from the plan that was used

`manifest.json` in the output folder has one entry per sheet in `sheets`. Its `plan` says what was decided:

```json
{"views": ["front", "top", "right"], "sections": {"top": {"axis": "y", "at": 0.0}}, "turned": false,
 "datums": {"A": {"axis": "z", "at": 0.0}, "B": {"axis": "x", "at": -30.0}},
 "round_datums": {}, "axis_datum": null, "mates": {"16": "BALL BEARING 688"},
 "origin": {"x": -30.0, "y": -20.0, "z": 0.0}, "box": [-30.0, -20.0, 0.0, 30.0, 20.0, 12.0]}
```

- `datums` are flat faces, given by axis and position. `round_datums` are bores and bosses, such as
  `{"B": {"diameter": 62, "axis": "z"}}`. `axis_datum` is the diameter that carries A on a turned part.
- `mates` lists the diameters that sit in or on another part, with its name. These are the best candidates for a datum.

`box` is `[x min, y min, z min, x max, y max, z max]` of the part **in the drawing frame**. Use these numbers for
everything below.

## See what has no size yet

The same entry has a list `no_size`: every feature that the sheet leaves to the CAD model, in the drawing frame. An empty
list means that the sheet says everything.

```json
"no_size": [
  {"what": "hidden edge", "axis": "x", "at": 10.198},
  {"what": "boss", "size": "Ø 1"},
  {"what": "profile"}
]
```

- An entry with `axis` and `at` is a position without a dimension. Add it with `dims`. When the name starts with `hidden`, no
  view shows it yet: add the view first, with `views` or `section`.
- An entry with `size` is a feature without a callout, `text` is a callout that found no room. A larger sheet or a detail helps.
- `profile`, `drafted corner`, `compound angle` and `engraved mark` are shapes that a few numbers cannot describe. The note
  that points to the CAD model is right for them.

## The drawing frame

After the front view is chosen, the part is turned so that, in the front view, **x points right, y points up and z points
at the reader**. `front` and `up` are the only keys that use the axes of the CAD model. All others use the drawing frame.
So when you change `front` or `up`, draw once, read the new `box`, and then set the rest.

| View | Right on the sheet | Up on the sheet | Looks along |
| --- | --- | --- | --- |
| front | x | y | z |
| back | -x | y | z |
| top | x | -z | y |
| bottom | x | z | y |
| right | -z | y | x |
| left | z | y | x |

## Keys

| Key | Value | Effect |
| --- | --- | --- |
| `front` | `"+x"`, `"-x"`, `"+y"`, `"-y"`, `"+z"`, `"-z"` | The side of the CAD model that faces the reader |
| `up` | same | The direction of the CAD model that points up. Give it together with `front` |
| `views` | list of view names | Exactly these views. The front view is always first and always there. Without this key, views are added by themselves for shapes that nothing shows |
| `section` | `{"view": "right", "at": 12.5}` | That view becomes a section. `at` is the position of the cut along the axis the view looks along (last column of the table). It has to lie inside the part |
| `section` | `{"axis": "y", "at": 0}` | The same, and the view is chosen for you |
| `section` | `false` | No section |
| `section` | not given | A section is chosen when there are bores or pockets. One more is added, free on the sheet (`front#0` in `sections` of the plan), when a wall or pocket is hidden from all sides. With `section` in the plan there is only the one you name |
| `datums` | `{"A": {"axis": "z", "at": 0}, "B": {"diameter": 62}}` | These surfaces carry the letters, instead of the ones chosen for you. A flat face is given by axis and position, a bore or boss by its diameter (with `axis` when several axes have that diameter). Dimensions start from the flat ones |
| `origin` | `{"x": 0, "y": -20}` | The dimensions of this axis start here. The letters stay where they are |
| `scale` | `"1:2"` | Fixed scale. When it does not fit, a smaller one is used and the sheet gets a warning. ISO 5455 recommends 1, 2, 5, 10, 20 and 50 to 1, and 1 to these. Take another one, such as 3:1, only when the person wants it |
| `auxiliary` | `false` | No auxiliary view of a sloping portion. The slope is then given by the coordinates of its corners |
| `details` | list | Enlarged views. `at` is `[right, up]` **in the coordinates of that view**, `radius` is the size of the circle in millimetres of the part, `scale` is optional |
| `dims` | `{"x": [12.5, 40]}` | Dimensions that must be on the sheet: positions along an axis, as in `no_size`. The sheet reports it when no view shows an edge or a centre there |
| `skip_dims` | `{"y": [3.2]}` | Positions that need no dimension |
| `notes` | list | Text is an extra line in the notes of this sheet. `{"text": …, "view": "front", "at": [right, up]}` is a flag note: its number stands in a triangle in the list and at the place it belongs to |

Next to `plan`, a part takes `name`, `material`, `finish` and `kind` (`"make"` or `"buy"`). See [`OPTIONS.md`](OPTIONS.md).

## Recipes

**The part is shown upside down or from its dull side.** Set `front` and `up`. If you do not know the axes of the model,
try `"+z"`, `"-z"`, `"+x"` in turn with `--only P003` into a scratch folder. It takes seconds.

**The section runs past the hole that matters.** Take the coordinate of the hole from the sheet (or from a dimension:
origin plus value) and set `section.at` to it.

**A small groove cannot be read.** Find the place on the sheet with `python -m mechdraw look OUT P003 --zone …`, read its
coordinates from the dimensions, and add a detail with a radius a little larger than the groove.

**The part is held by another face, or located by another bore.** Set `datums`. A wrong position or diameter is answered with
the list of faces or diameters that exist, so a first guess is enough to find the right numbers.

**Only the zero point should move.** Set `origin` for that axis. The datum letters stay.

**The sheet is too full.** In this order: a larger sheet for the whole set, one more view in `views` so that dimensions
spread out, a detail, `"dimension_style": "ordinate"` in the main options.

**One size is missing.** Look it up in `no_size` and add its position to `dims`. **One size is too many.** Add its position to
`skip_dims`. If the same thing goes wrong on several parts, correct the rule instead (`mechdraw/features.py`, then `Dims` in
`mechdraw/part_sheet.py`), so that it is right for every part.

**A note belongs to one face or one hole.** Make it a flag note. Take `at` from the coordinates of that view, as for `details`.

## What you cannot override

The text of a callout, and the place of a single dimension on the sheet. In the plan, both follow from the recognised features and from
the rules in [`DRAFTING_RULES.md`](DRAFTING_RULES.md). If a callout is wrong, the recognition is wrong: correct it there.

A person can change both by hand on the web page, for this one sheet: see [`EDITING.md`](EDITING.md). What was changed there is kept when the plan changes.
