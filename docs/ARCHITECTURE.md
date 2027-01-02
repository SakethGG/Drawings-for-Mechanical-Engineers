# Architecture

```
STEP file
   │  loader.py        product tree, unique parts, instances, names, colours, make or buy
   ▼
Assembly ───────────────────────────────┐
   │  features.py      holes, slots, bosses, rounds, chamfers, teeth, turned axis
   │  mates.py         threads from the screws, datums from the fits
   │  orient.py        which side is the front
   ▼                                    ▼
PartPlan (part_sheet.py)          AsmSheets (assembly_sheet.py)
   views, sections, datums          section or outside view, exploded views, balloons
   │                                    │  explode.py   directions and distances
   │                                    │  interface.py free mounting holes and shaft ends
   │  projection.py   exact hidden-line removal and sections (OCC)
   │                                    │  scene.py     the same for many parts, clipped against a depth buffer (raster.py)
   ▼                                    ▼
Dims (part_sheet.py): features become dimensions, notes and hole tables
   ▼
View (view.py): places dimension lines, leaders, tags, datums without collisions; marks.py draws each one from its numbers
   ▼
layout.py, frame.py: views, tables, notes and title block on a sheet
   ▼
Sheet (canvas.py): a list of lines, arcs, polygons, texts and pictures in millimetres on paper
   │  edit.py          lays over it what a person has changed by hand
   │  qa.py            checks the finished sheet and the whole set
   ▼
backends.py: SVG, PDF, DXF, PNG
```

`pipeline.generate` runs all of it and writes the output folder. The command line (`cli.py`), the web server (`web/app.py`)
and the tests all call it.

## Files

| File | Job |
| --- | --- |
| `standards.py` | Sheet sizes, scales, line widths, densities, and the `Options` class. **Change drafting constants here** |
| `loader.py` | STEP through the XCAF reader. Equal solids become one `Part` with many `Instance`s, also in a flat file where every copy was saved at its final place (`_motion` finds the movement between two copies). `clean_name`, `classify` |
| `features.py` | Reads the faces of a solid and recognises features. Everything that is dimensioned comes from here |
| `mates.py` | Compares neighbours in the assembly: which hole holds a screw, which diameter carries a bearing or another part |
| `orient.py` | Turns a part into its drawing position |
| `projection.py` | `hlr` (hidden lines), `section`, `Projection` and `Curve`. View frames are in `FRAMES` |
| `raster.py` | Meshes, a small depth-buffer renderer (numba), shaded pictures |
| `scene.py` | Line drawings of many parts at once |
| `explode.py` | Finds the direction in which each part can leave and how far it must go |
| `interface.py` | Reads from the assembly where it is bolted down and which shaft ends are free, for the reference sizes on the assembly drawing |
| `part_sheet.py` | `PartPlan` decides, `Dims` dimensions, `PartSheet` tries scales until a sheet passes the checks |
| `tilt.py` | Finds portions of a part that are inclined to the rest and describes them in a frame of their own, for auxiliary views |
| `assembly_sheet.py` | General arrangement, exploded sheets, parts list |
| `view.py` | One view with everything written on it. Collision handling is here |
| `marks.py` | Every kind of mark (size, note, balloon, datum, tag …): `DRAW` makes its lines and texts from plain numbers, `MOVE` changes these numbers when it is dragged |
| `layout.py` | Projection grid, centring, search for free places |
| `frame.py` | Border, zones, title block, tables, notes |
| `canvas.py` | Drawing primitives, text widths, `Sheet` |
| `backends.py` | Output formats |
| `qa.py` | All automatic checks. Rule names are the ones in [`DRAFTING_RULES.md`](DRAFTING_RULES.md) |
| `review.py` | `look`: picture of a sheet or a zone of it |
| `limits.py` | Tables of ISO 286, ISO 2768 and ISO 492 |
| `tolerances.py` | Accepted tolerances: names of features, texts, and `Tolerances`, which hands each one to the text that carries the size |
| `approval.py` | From suggestion to option: `brief`, `suggest`, `decide`, `apply`. The list lives in `review.json` next to the drawings |
| `edit.py` | Changes by hand: the stored sheets (`base`), the list of changes (`check`, `load`, `save`), `places` to which a new size can go, `apply` |
| `ai/providers.py` | One question to any AI model, with a schema for the answer. With a key: Claude through Anthropic's package, all others through OpenAI's. With a plan: through `programs.py` |
| `ai/programs.py` | Claude Code and Codex, the programs that a person has signed in to: finds them, says whether they can be used, starts them without their own tools, for one question (`ask`) or a message of the chat (`talk`) |
| `ai/agents.py` | The four agents of a review and the order in which they work |
| `rebuild.py` | The rebuild test: numbers printed on a sheet, steps written with them, the solid they give, and its comparison with the model. The results live in `rebuild.json` next to the drawings |
| `ai/rebuilder.py` | An AI model as the reader of that test |
| `jobs.py` | `run_many`: runs kernel calls in child processes with a time limit. `Workers`: processes that draw whole sheets |
| `children.py` | How other programs are started and ended: without a window of their own, and together with everything that they have started |
| `files.py` | Replaces a file in one step (`put_in_place`) and deletes files and folders (`take_away`), also while somebody uses them, which Windows does not like |
| `web/app.py`, `web/worker.py` | FastAPI server and the process that reads an upload |
| `viewer.py`, `meshes.py` | The CAD Viewer: `viewer.read` turns any file that it opens into parts, places, meshes and edges, `viewer.apart` finds out with `explode.plan` how they come apart. `meshes.py` reads the formats without solids (STL, OBJ, PLY, 3MF, glTF) and splits a mesh into its bodies. Neither is used for a drawing |
| `web/editor.py` | What the editor on the page asks for: a sheet as separate pieces, and the same after a change that is only tried |
| `web/keys.py` | API keys of the person who runs the server |
| `web/assistant.py` | The chat: runs Claude Code or Codex, one process for each message, reads what they report and keeps the conversation |
| `web/tools.py` | The seven tools that they get there, as a server for the Model Context Protocol. What a proposed change may hold, and what it does in words |
| `desktop.py`, `windows.py` | The application: the same server and page in a window of their own, see [`APP.md`](APP.md). What only Windows needs for that |
| `web/static/` | The page. Plain JavaScript modules, three.js for the 3D view, no build step. `edit.js` is the editor, `review.js` the AI review, `rebuild.js` the rebuild test, `chat.js` the chat, `service.js` who does it, for all three. `viewer3d.js` is the preview of a model, `bench.js` adds selecting, hiding and moving to it, and `cad.js` is the page of the CAD Viewer around it, see [`VIEWER.md`](VIEWER.md) |

## Things worth knowing

- **Frames.** A frame is `(n, r, u)`: towards the viewer, right, up. The front view of a part always has `r = x` and `u = y`
  after `orient`.
- **Units.** Models are millimetres. Views are paper millimetres, with the origin of the part at (0, 0). Sheets are paper
  millimetres from the bottom left corner. Text height means capital height.
- **How a scale is chosen.** `PartSheet.build` starts with the largest standard scale that could fit and draws the whole
  sheet. If it does not fit or `qa.check_sheet` finds an error, the next smaller scale is tried. If the view would become
  too small to read, fewer secondary dimensions are used (`density` 1, 0.65, 0.4, 0.25) and the sheet gets the note about the
  limited dimensions.
- **How missing views are found.** `PartSheet._complete` dimensions the part once at 1:1 on no sheet (`_trial`). `Dims.hidden` then holds the
  positions that no view shows, `Dims.unseen()` the profiles that no view shows square on. Each further view and up to six cuts are
  scored by what they would show, and the smallest set that shows most is taken. `build` draws the sheet with them and compares it
  with the first plan if anything is still open. A free cut is named like the view it resembles, `front#0`.
- **Nothing is left out silently.** A feature that gets no size goes into `Dims.model_defined`. From there it reaches the note on
  the sheet, `no_size` in the manifest and the check report. When you add a feature type, keep it that way.
- **Every location once.** `Dims.loc` collects positions along x, y, z. `_emit` gives each one to the view that shows it
  best and never to a view that does not show it. Holes, slots and bosses are the exception: each one is located in the view
  where it looks round, even if the same coordinate already stands in another view. The same goes for a wall that the chosen view
  hides (`Dims.edge_part` says how much of it can be seen there).
- **Radii.** `Dims._rounds` marks the important ones. What is left goes to `Dims._unmarked`, which leaves one value for fillets and one
  for rounds in the note and marks the others. `features.fillet_runs` counts the places.
- **Labels are placed by cost.** Leaders, tags, datums and balloons try many positions, and the cheapest one without a
  collision wins. When nothing works, the item goes into `view.dropped`, and the checker reports it.
- **A mark is numbers first.** `View.put(kind, name, **q)` draws a mark from plain numbers `q` with `marks.DRAW[kind]` and keeps them as an item of the sheet. Every
  primitive knows its item (`of`). So a mark can be moved or reworded later without the model: change `q`, draw it again. Never add lines to a view for a
  mark that a person should be able to move; give it a kind in `marks.py`.
- **Names of marks last.** `front/dim:x:-50:50` is made of the view and of places on the part, never of a position on the paper or a running number. Changes by hand are
  tied to it, so a new kind of mark needs a name that stays the same at another scale.
- **Two layers.** `sheets.json.gz` holds the sheets as they were generated, `edits.json` what a person has changed. `pipeline.publish` lays one over the other,
  checks, and writes the files. `pipeline.rewrite` does it again without the model and writes only the sheets that differ. While it writes, a file named
  `unfinished` lies in the folder: if it is still there at the next start, all sheets are written.
- **What follows a drawing.** A request that draws the whole set may carry a wish, `?rebuild_by=codex`: see `wished` in `web/app.py`. When the set is drawn, the same task checks who can
  do it (`granted`) and starts the rebuild test, so the page may be closed. The state of the job goes from `drawing` to `queued` without a `done` in between. The key is
  looked up at that moment and never stored with the job.
- **A program of somebody else.** `ai/programs.py` knows the command lines and the output of Claude Code and Codex. Both change often. `tests/fake_programs.py` plays them as they were at
  versions 2.1.353 and 0.167.1. When a new version stops working, compare it with this file first. Settings that switch tools off must be tried with the real program: an unknown
  setting of Codex is ignored without a word.
- **A model that is only looked at** is a job like any other, with `view` in its `job.json`. Its file may have another format (`input.stl`), and `drawable` in `parts.json` says whether the set-up page may
  open it. Bodies without a solid have `loose` in `model.json.gz` and are missing in `parts.json`, because the ids there have to be those of the drawing. Where its parts go when it is pulled apart
  (`explode.json`) is worked out when the page asks for it, next to the queue of the drawings.
- **The kernel can crash.** OCC can hang or end the process on bad geometry. `jobs.run_many` runs each call in a child process
  and returns a faceted fallback or an error. OCC's own parallel meshing deadlocks after a fork, so it stays off.
- **Two ways to start a child.** Linux forks one for every call. Windows and macOS cannot do that, so there a few helper
  processes stay alive and get the shapes in the kernel's binary format. Both ways give the same drawings
  (in 1 of 39 sheets of a large robot, a note pointed at another of three equal chamfers).
  `MECHDRAW_START=spawn` selects the second way on Linux: run the tests with it after a change in `jobs.py` or `pipeline.py`.
- **What travels between processes** must pickle, and its functions must live at the top of a module. `jobs.py` teaches shapes
  and transformations to pickle. A script of your own that calls `pipeline.generate` needs `if __name__ == "__main__":`.
- **Windows.** A child ends together with its parent through a job object (`children.end_children_with_me`), elsewhere through the
  process group. numba needs Microsoft's C++ runtime, which comes with the package `msvc-runtime`.
- **Speed and memory.** A robot with 56 different parts and 345 in total takes about three minutes on four cores. With helper
  processes it needs about 3 GB of memory, a small assembly about 1.5 GB.

- **A model only fills in forms.** It gets pictures and JSON and returns JSON that matches a schema. It calls no tools and runs no commands. What it says goes
  through `approval.check` like the file of any other agent, so a new kind of tolerance needs no change in `ai/`.
- **Names of features are positions.** `hole:z:62` holds in the drawing frame of one plan. When `front` or `up` changes, the frame turns and the
  names with it: entries that find nothing are errors on the sheet, and the page marks them.

## How to add something

**A new feature type** (for example T-slots): recognise it in `features.analyse`, add its faces to `F.taken` so that they are
not dimensioned twice, dimension it in a new `Dims._tslots`, and add a test with a small solid that has one.

**A new geometric tolerance**: one line in `tolerances.GEOMETRIC` and its sign in `canvas._strokes`. The lists for the models follow.

**Another AI service**: if it understands the format of OpenAI, one line in `providers.PROVIDERS`. Otherwise a subclass of `Client` with `_send` and `models`.

**Another format for the CAD Viewer**: a function in `meshes.py` that returns `Mesh`es, or a reader of the kernel in `loader._document`, and the ending in `viewer.MESH` or `viewer.SOLID`. The page takes the list from there.

**A new kind of mark**: a function in `marks.DRAW` and one in `marks.MOVE`, `put` it in `view.py`, say in `edit.MAY` what a person may do with it, and add a case to `tests/test_edit.py`.

**A new check**: add it in `qa.check_sheet`, give it a rule name, write the rule into `DRAFTING_RULES.md`, and add a test that
breaks it on purpose.

**A new sheet size, scale or line width**: `standards.py` only.

**A company title block**: `frame.title_block`. Keep the names of the fields in `sh.meta`, because the checks read them.
