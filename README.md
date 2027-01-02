# Mechdraw

Give it a CAD assembly. Get back the complete drawing set: assembly drawing, exploded views with balloons, parts list, and
a dimensioned sheet for every made part. As PDF, DXF and SVG, checked by a program and ready for a person to review.

![The web page with a set of drawings. In the chat, Codex proposes an enlarged detail and shows the new sheet](docs/images/web.png)

| Detail sheet | Exploded view |
| --- | --- |
| ![Detail sheet of a bearing housing](docs/images/detail.png) | ![Exploded view with parts list](docs/images/exploded.png) |

## Start

The application is the easiest way. It needs neither Python nor a browser. Download it from the
[latest release](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers/releases/latest). More about it is in [`docs/APP.md`](docs/APP.md).

**Windows 10 or 11**

1. Download the file that ends in `windows.exe` and open it. If your browser warns you about it, choose to keep it.
2. Windows says that it protected your PC, because the file has no paid certificate. Choose *More info*, then *Run anyway*.
3. Click through the setup. After that Mechdraw is in the Start menu.

**Mac with an Apple processor** (macOS 14 or later)

1. Download the file that ends in `.dmg`, open it and drag Mechdraw to Applications.
2. Start it. macOS blocks the first start, because the application has no paid Apple certificate. Open System Settings,
   *Privacy & Security*, and choose *Open Anyway*.

### In the browser

This works on Linux and on Macs with an Intel processor too, and it is the way to work with the sources.
On [the GitHub page](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers) press
**Code**, then **Download ZIP**, and unpack the file. Or run `git clone https://github.com/SakethGG/Drawings-for-Mechanical-Engineers.git`.
Then follow the steps for your computer. You need no Docker. The first start installs everything into this folder and takes a few
minutes (internet connection, about 600 MB). After that it takes seconds. It needs Python 3.11, 3.12, 3.13 or 3.14 (64-bit).
**Python 3.15 does not work yet**: the geometry library is not available for it.

**Windows**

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

### The first drawing

Drop a STEP file on the page, choose the sheet size and the other options, and press **Generate drawings**. A switch above that
button lets an AI agent [test the sheets](docs/REBUILD.md) right after. It is off until you turn it on. Two examples are on the
start page. It also lists **your drawings**, to open or delete them.

| Tested | How |
| --- | --- |
| Linux | Python 3.11, 3.13 and 3.14, all tests |
| Windows | The application and its setup on Windows 11 (with an ARM processor), Windows Server 2022 and 2025. `Start-Windows.bat` and all tests with Python 3.11, 3.13 and 3.14 on Windows Server 2025. All of this on computers of GitHub, [after every change](https://github.com/SakethGG/Drawings-for-Mechanical-Engineers/actions/workflows/windows.yml) |
| Mac | Python 3.13 on an Apple processor, all tests, and the application. Not tested on a Mac with an Intel processor |

### Only looking at a model

The **CAD Viewer** is in the title block of the sheet on the start page, under *Choose a file*. It opens STEP, IGES, BREP, STL, OBJ, PLY, 3MF and glTF
files. Select, hide, move and rotate parts, and pull the model apart with a slider. A STEP file goes from there to the drawings with one click. See
[`docs/VIEWER.md`](docs/VIEWER.md).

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
Creo or CATIA files cannot be read directly. The CAD Viewer opens [more formats](docs/VIEWER.md), but only for looking.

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

## What you can do with a finished set

- **Edit it on the page.** Move, reword, remove and add dimensions, notes and texts, change the title block, revisions and parts
  list, or choose other views. The checks run again while you work. See [`docs/EDITING.md`](docs/EDITING.md).
- **Let an AI model review it.** It improves the views, suggests tolerances with a reason for each, and lists what only you can
  decide. See [`docs/AI_REVIEW.md`](docs/AI_REVIEW.md).
- **Let Claude or Codex work on it.** In a chat next to the sheets they improve a sheet, explain findings and suggest fits. You see
  the new sheet first, and nothing changes before you accept it. See [`docs/CHAT.md`](docs/CHAT.md).
- **Test it by rebuilding.** An AI model that sees only a detail sheet builds the part again, and the result is compared with
  your model. A difference shows that the sheet lacks something. Turn it on before you draw, or start it later. See
  [`docs/REBUILD.md`](docs/REBUILD.md).

The last three are optional, and the only parts that send anything over the internet. **They need no API key**: with a Claude or ChatGPT
plan, Claude Code or Codex on your computer does the work. The review and the rebuild test also run with an API key, or with a model on
your own computer (Ollama).

## What it does not do

- **It does not decide tolerances.** The AI review can suggest them, and you can type them in the editor. Only what you accept is
  printed. Until then the title block says that none are assigned.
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
| [`docs/EDITING.md`](docs/EDITING.md) | Changes by hand on a finished set |
| [`docs/AI_REVIEW.md`](docs/AI_REVIEW.md) | The AI review, and how suggestions are accepted |
| [`docs/CHAT.md`](docs/CHAT.md) | The chat with Claude or Codex: how to set it up, what they can do, and what leaves your computer |
| [`docs/REBUILD.md`](docs/REBUILD.md) | The rebuild test |
| [`docs/VIEWER.md`](docs/VIEWER.md) | The CAD Viewer |
| [`docs/APP.md`](docs/APP.md) | The applications for Mac and Windows |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | How the code works |
| [`docs/ROADMAP.md`](docs/ROADMAP.md) | What is planned |

## Web server

It listens only on your own computer. There is no login, so put your own access control in front of it before you make it
reachable for others. Uploads and results stay in `data/` and are deleted a week after their last
change. The settings are in [`docs/OPTIONS.md`](docs/OPTIONS.md). The applications keep everything until you delete it.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
MECHDRAW_START=spawn python -m pytest -q    # on Linux: the same with the child processes of Windows and macOS
```

## Licence

Mechdraw is open source under the [MIT licence](LICENSE). You may use it, change it and pass it on, also commercially, as long as the
licence text stays with it. It comes without any warranty, so check every drawing before something is made from it.

A font and the 3D viewer come from others and have licences of their own: see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
