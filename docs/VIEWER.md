# The CAD Viewer

For looking at a model, without drawing anything. Your file is never changed.

![The bearing unit, pulled apart. One end cover is selected and has arrows to move it](images/viewer.png)

**Open a file:** on the start page, choose *CAD Viewer* in the title block of the sheet, or drop a file on it. In the viewer, *Open another file* or drop one on the model.
A set that you have set up or drawn has a button *CAD Viewer* at the top, and the viewer has one that leads back to the drawings.

## What you can do

| | How | Key |
| --- | --- | --- |
| Turn, shift, zoom | Drag, drag with the right button, scroll | |
| Select | Click a part, or its name in the list. With Shift, Ctrl or ⌘ you add more. A click on a group selects all of it | `V` |
| Move | Drag a part. Or select it and pull an arrow: then it moves along one axis of the model. The list shows how far | `M` |
| Rotate | Select a part and turn it by a ring. Hold Shift for steps of 15° | `R` |
| Hide | The eye in the list, or *Hide* for what is selected | `H` |
| Show only, show all | | `I`, `A` |
| Explode | The slider at the bottom | |
| Put back | The selected parts go back to their place. When none is selected, all do | `B` |
| Undo | The last move or hide | `Ctrl+Z`, `⌘Z` |
| Fit | Shows everything, or what is selected | `F` |
| Z up, Y up | Another axis of the model points up. Some files do not say which one it is | |

**How it explodes.** The parts go the way on which they can really be taken out, screws first, as on the exploded sheets. This is worked out after the model is on the screen. It takes
a moment, with some hundred parts about ten seconds. Until then, and for more than 600 parts, they move straight away from the middle.

The page keeps what you have moved and hidden until you open another file or load the page again. It is not stored.

## What it opens

| Format | What you get |
| --- | --- |
| STEP (`.step`, `.stp`) | Parts with names, colours and groups. The only format that can be drawn |
| IGES (`.igs`, `.iges`) | Solids, or surfaces that are joined to bodies where they meet |
| BREP (`.brep`, `.brp`) | The format of Open CASCADE and FreeCAD |
| STL, PLY | One mesh. Every separate body in it becomes a part, also where bodies touch |
| OBJ | Its objects or groups |
| 3MF | Its objects, with names and colours |
| glTF (`.glb`, `.gltf`) | Its tree, names and colours. Without compression (Draco, meshopt), and as one file |

- SolidWorks, Inventor, Fusion, CATIA, Creo and other programs keep their own formats secret. Export the model as STEP there.
- STL, OBJ, PLY and BREP files do not say in which unit they are, so the sizes stand there without one.
- A mesh with more than 500 separate pieces stays one part.
