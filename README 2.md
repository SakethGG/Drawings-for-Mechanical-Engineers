# Mechdraw

Give it a CAD assembly. Get back the complete drawing set: assembly drawing, exploded views with balloons, parts list, and
a dimensioned sheet for every made part. As PDF, DXF and SVG, checked by a program and ready for a person to review.

![Web interface](docs/images/web.png)

| Detail sheet | Exploded view |
| --- | --- |
| ![Detail sheet of a bearing housing](docs/images/detail.png) | ![Exploded view with parts list](docs/images/exploded.png) |

## Start

You need no Docker. Unpack the zip file first, then follow the steps for your computer. The first start installs everything
into this folder and takes a few minutes (internet connection, about 600 MB). After that it takes seconds.

**Windows 10 or 11**

1. Double-click `Start-Windows.bat`. If Windows warns you, choose *More info* and *Run anyway*, or *Run*.
2. If it asks for Python, type `Y` and press Enter. It then keeps its own copy of Python in this folder.
3. The page opens in your browser. Keep the black window open while you work, and close it to stop.

If Windows refuses to open the file at all: right-click the zip file, choose *Properties*, tick *Unblock*, press OK, and unpack
it again.

**Mac**

1. Install Python 3.13 with the [installer from python.org](https://www.python.org/ftp/python/3.13.17/python-3.13.17-macos11.pkg).
2. Double-click `Start-Mac.command`. If macOS blocks it, open System Settings, *Privacy & Security*, and choose *Open Anyway*.
   The page opens in your browser. Keep the window open while you work.

**Linux**: run `python3 start.py` in this folder.

On the page, drop a STEP file, choose the sheet size and the other options, and press **Generate drawings**. Two examples are on
the start page.

Mechdraw needs Python 3.11, 3.12, 3.13 or 3.14 (64-bit). **Python 3.15 does not work yet**: the geometry library is not
available for it.

| Tested | How |
| --- | --- |
| Linux | Python 3.11, 3.13 and 3.14, all tests |
| Windows | Python 3.13 and all packages for Windows, run in Wine, a Windows emulator: first start, web page, drawings, all tests. Not yet on a real Windows PC |
| Mac | Not tested. The packages for Intel and Apple processors exist, and the program works there the same way as on Windows |

### By hand

```bash
python3 -m venv .venv && . .venv/bin/activate      # Windows: py -3.13 -m venv .venv, then .venv\Scripts\activate
pip install -r requirements.txt
python -m mechdraw serve                           # then open http://127.0.0.1:8000
```

Without the web page:

```bash
python -m mechdraw inspect assembly.step                         # what is in the file
python -m mechdraw draw assembly.step -o out/job --set sheet=A2  # the whole set
python -m mechdraw look out/job 3 --zone B2-D5                   # picture of a part of sheet 3
```

With Docker, if you prefer it (this route is untested):

```bash
docker build -t mechdraw .
docker run --rm -p 127.0.0.1:8000:8000 -v mechdraw-data:/data mechdraw
```

## What it reads

One STEP file (`.step`, `.stp`) with solid bodies. Every CAD program can export it. Native SolidWorks, Inventor, Fusion,
Creo or CATIA files cannot be read directly.

## What it draws

- **Detail sheets.** The front view is the side that shows the most. Further views, sections, cross-sections of shafts, and
  enlarged details are added when they show something new. Holes with counterbores, countersinks and patterns, slots, keyways,
  flats, radii, chamfers, teeth, hexagons. Dimensions start at datums A, B and C, which are the surfaces that locate the part
  in the assembly: mounting faces, bearing seats, bores that carry another part. Many holes go into a hole table.
- **Assembly drawing.** Three views and a picture, with a section through the mechanism where that explains more. Reference
  sizes for whoever installs it: overall size, mounting holes, diameter and height of the shaft.
- **Exploded views.** Parts move apart along the axes on which they are assembled. Large assemblies get one more sheet per
  subassembly, and items that stay hidden are shown once more from another side.
- **Parts list.** Made parts first. Screws, bearings and other bought parts are recognised by name.
- **Sheet.** Border with zones, title block, revision table, projection symbol, notes. A4 to A0 and ANSI A to E, ISO or ASME
  practice, first or third angle, millimetres or inches.
- **A check of the result.** Overlapping text, missing dimensions, balloons without a row, and about twenty other things are
  tested on every sheet. The report is part of the download.

## What it does not do

- **Tolerances are not assigned**, and the title block says so. They are the next step: [`docs/ROADMAP.md`](docs/ROADMAP.md).
- It does not know material and finish. Enter them in the parts table. Nothing is invented.
- Threads are usually missing in STEP files. They are inferred from the screws in the assembly, and marked for confirmation.
- Organic castings and printed parts cannot be fully dimensioned on paper. Their sheets carry the main sizes and refer to the
  CAD model. The manifest lists every feature that has no size.
- **A competent engineer has to review every sheet** before something is made from it.

## For AI agents

Agents start with [`AGENTS.md`](AGENTS.md) (Claude Code reads [`CLAUDE.md`](CLAUDE.md), which points there). The working method
is a skill: [`.claude/skills/cad-drawings/SKILL.md`](.claude/skills/cad-drawings/SKILL.md).

| File | Content |
| --- | --- |
| [`docs/DRAFTING_RULES.md`](docs/DRAFTING_RULES.md) | The rules, with the check that enforces each one |
| [`docs/REFERENCE_PATTERNS.md`](docs/REFERENCE_PATTERNS.md) | What was learned from published guides and real drawings |
| [`docs/REVIEW_CHECKLIST.md`](docs/REVIEW_CHECKLIST.md) | What to look at before a set is handed over |
| [`docs/OPTIONS.md`](docs/OPTIONS.md) | All options |
| [`docs/PLAN_OVERRIDES.md`](docs/PLAN_OVERRIDES.md) | How to change views, sections, details, datums, origins and single dimensions of a sheet, and how to add flag notes |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | How the code works |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | Tolerances and other plans |

## Web server

It listens only on your own computer. There is no login, so put your own access control in front of it before you make it
reachable for others. Uploads and results stay in `data/` and are deleted after a week. The settings are in
[`docs/OPTIONS.md`](docs/OPTIONS.md).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
MECHDRAW_START=spawn python -m pytest -q    # on Linux: the same with the child processes of Windows and macOS
```

## Licences of included files

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
