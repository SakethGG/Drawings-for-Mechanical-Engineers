# Options

Options come from a JSON file (`-c options.json`), from the command line (`--set sheet=A2`), or from the web form. All of
them are optional. The definitions are in `mechdraw/standards.py` (`Options`). A misspelt key or a wrong type is refused with a message.

## Sheet and standard

| Key | Default | Values | Meaning |
| --- | --- | --- | --- |
| `sheet` | `"A3"` | `A4` … `A0`, `ANSI A` … `ANSI E`, `auto` | Sheet size, landscape. `auto` picks the smallest size that stays readable, for each part |
| `standard` | `"ISO"` | `ISO`, `ASME` | Position and direction of dimension text, position of notes and zones, wording |
| `projection` | `"first"` | `first`, `third` | First angle is usual in Europe and India, third angle in the USA and Canada |
| `units` | `"mm"` | `mm`, `in` | Unit of the numbers on the sheet. The model is always read in its own unit |
| `decimals` | `2` | 0 to 4 | Trailing zeros are dropped in millimetres and kept in inches (at least two decimals) |
| `scale` | `"auto"` | `"auto"`, `"1:2"` | One fixed scale for all detail sheets. Leave it on `auto` |
| `up_axis` | `"auto"` | `auto`, `y`, `z` | The axis of the model that points up |

## What to draw

| Key | Default | Meaning |
| --- | --- | --- |
| `assembly_sheet` | `true` | General arrangement with overall sizes |
| `exploded_sheet` | `true` | Exploded views with balloons and the parts list |
| `part_sheets` | `true` | One detail sheet for every made part |
| `sections` | `true` | Section views where the inside matters |
| `hidden_lines` | `"auto"` | `auto`: only when they help. `show`, `none` |
| `tangent_edges` | `false` | Thin lines where a rounding meets a face |
| `isometric` | `true` | Pictorial view on detail sheets |
| `shaded_iso` | `true` | Shaded picture instead of lines only |
| `datums` | `true` | Datum symbols A, B, C |
| `hole_tables` | `true` | Table instead of dimensions when a view has many holes |
| `dimension_style` | `"auto"` | `auto`: from the datum, holes of a pattern by their spacing, ordinates when a side gets crowded. `baseline`: everything from the datum. `ordinate` |
| `revision_block` | `true` | Revision table, first row "INITIAL RELEASE" |
| `formats` | `["pdf", "dxf", "svg"]` | Files in the ZIP. `png` may be added |

## Title block and notes

| Key | Default | Meaning |
| --- | --- | --- |
| `company`, `project` | empty | Top row of the title block. The project field appears only when it is filled in |
| `drawn_by`, `checked_by`, `approved_by` | empty | Leave the last two empty until a person has done it |
| `revision` | `"A"` | |
| `date` | today | |
| `number_prefix` | from the file name | Drawing numbers: `PREFIX-000` for the assembly, `PREFIX-001` and up for the parts |
| `default_finish` | empty | Finish for parts that have none of their own |
| `coating` | empty | `after`: parts with a finish get the note `ALL DIMENSIONS APPLY AFTER COATING`. `before`: the same with BEFORE. A coating adds thickness, so the shop has to know which one is meant |
| `surface_finish` | empty | General roughness, for example `Ra 3.2` |
| `notes` | `[]` | Lines for the notes of every detail sheet |

## Parts

`parts` holds settings for single parts. The ids come from `python -m mechdraw inspect FILE.step` and stay the same as long as
the file does.

```json
"parts": {
  "P001": {"name": "BEARING HOUSING", "material": "ALUMINIUM 6061-T6", "finish": "ANODISE CLEAR"},
  "P007": {"kind": "buy"},
  "P009": {"plan": {"front": "+y", "up": "+z"}}
}
```

| Key | Meaning |
| --- | --- |
| `name` | Title and parts list description |
| `material` | Text for the title block. Mass is calculated when the density is known (list in `mechdraw/standards.py`) |
| `finish` | Text for the title block |
| `kind` | `make`: gets a detail sheet. `buy`: only a row in the parts list |
| `plan` | Views, sections, origin, scale, details, single dimensions, flag notes. See [`PLAN_OVERRIDES.md`](PLAN_OVERRIDES.md) |

## Settings of the web server

These are environment variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `MECHDRAW_DATA` | `data/` in the repository | Uploads and results |
| `MECHDRAW_MAX_MB` | `300` | Largest upload |
| `MECHDRAW_KEEP_HOURS` | `168` | Jobs are deleted after this time |
| `MECHDRAW_JOBS` | `1` | Jobs that run at the same time. Each one already uses several cores |
| `MECHDRAW_READ_SECONDS` | `600` | Time limit for reading a file |
| `MECHDRAW_DRAW_SECONDS` | `3600` | Time limit for drawing a set |
