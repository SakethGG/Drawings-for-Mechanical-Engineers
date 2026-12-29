# Drafting rules

The rules this generator follows, why they exist, and where they are enforced. "Check" names the rule in
`mechdraw/qa.py` that reports a violation; "eye" means that only a person or an agent can judge it.
Letters in brackets point to the sources in [`REFERENCE_PATTERNS.md`](REFERENCE_PATTERNS.md).

The one sentence behind all of them: **a machinist who has only this sheet can make the part, and there is only one way
to read it.**

## 1. Sheet

| Rule | How it is done here | Check |
| --- | --- | --- |
| Standard sheets with border, zones and centring marks | ISO A4 to A0, ANSI A to E. ISO zones count from the top left, ASME from the bottom right | inside-frame |
| Title block bottom right, parts list stacked on top of it, revision table top right, notes in a free corner: bottom left for ISO, top left for ASME [N, G, S] | `frame.py`, `layout.py` | block-overlap |
| Standard scales only [B, I46] | ISO sheets use the recommended series 1, 2, 5, 10, 20, 50 both ways (`standards.usable_scales`). 4:1, 1:2.5 and 1:25 step in only where the next recommended scale would be much smaller. The largest scale that fits and passes the checks wins. More than 10:1 only for parts smaller than 4 mm | standard-scale |
| Two line widths, about 2:1 [M] | Outlines 0.5 mm, everything else 0.18 to 0.25 mm. One step wider on A1 and larger. A chain line starts and ends with a long dash [B] | eye |
| Text can be read on the print [N] | Capital height 2.5 mm on A4, 3 mm on A3, 3.5 mm on larger sheets | text-height |
| One letter means one thing per sheet [N] | Views and details carry on after the datum letters. I, O, Q, S, X and Z are never used | datums |

## 2. Views

| Rule | How it is done here | Check |
| --- | --- | --- |
| As few views as define the part, and no fewer [E, M] | Each view must show a feature that no other view shows. A thin plate gets one view and a section | needs-view, eye |
| What no planned view shows gets a view of its own [E, M] | The sheet is worked out once without paper. If a size has no view that shows its edge, or a sloping or round wall is nowhere seen in its true shape, the fewest further views that show it are added: from the other sides, or one more section. Of equally many the plain view wins over the cut. A shape that only hidden lines show counts as not shown. The added view replaces the planned one from the opposite side when it says the same. All of this only when the finished sheet leaves out less and has no new errors, otherwise the first plan is drawn | needs-view, limited-dimension |
| The front view shows the most typical shape in the position of use [B] | Outline, holes, steps and chamfers are scored for each side, equal holes only once. The model's own "up" is kept and the broad seat is at the bottom. Turned parts lie on their side with the heavy end to the left, as in the lathe | eye |
| A view that a section repeats is left out [B, L] | A flange with one cross hole needs the round view and the section, not the elevation as well. The section must show every hole and every edge that the dropped view showed | eye |
| A sloping portion is shown square on [B] | An auxiliary view (`VIEW D`) of the inclined part only, broken off where the rest begins, with an arrow and its letter at the view that shows the slope as an edge. The angle, the thickness and the place of the slope are given there, the true shape in the auxiliary view. At most two | view-letters, eye |
| Centre lines in all views [B] | Every bore and boss of some size shows its axis in each view that sees it from the side. Lines on the same axis are joined into one. Parts that are given across the middle show the line of symmetry | eye |
| Centre marks in all views [B] | A hole, boss, slot end or toothed form gets its centre mark in each view that shows it round, not only where its note stands. So do the pitch circle and the thin circle of a thread. The axis of a turned part runs through each view from the side. An enlarged detail shows the axes, marks and threads of its view again, drawn for its own scale. On a face with more holes than a table can hold only the largest are marked | centre-marks |
| Views line up and sit on the side that the projection method demands | First angle: the view from the right is on the left. Third angle: on the right. The symbol is in the title block | view-alignment, projection |
| Hidden lines only where they add something [T] | Off as soon as a section shows the inside; on for simple parts with holes that no section cuts | eye |
| No tangent edges [T] | Off. Option `tangent_edges` | eye |
| A picture helps the reader | Shaded isometric view, upper right, at most a third of the sheet width | eye |

## 3. Sections and details

| Rule | How it is done here | Check |
| --- | --- | --- |
| Section through the axis when there are bores, counterbores or pockets | The plane that explains the most, large bores before screw holes. The front view itself is cut when the part is the same on both sides of the plane. The cutting line on the neighbouring view is a thin chain line with thick ends, arrows and letters [B, I46]. A turned part that needs only one view is cut along its axis without label or cutting line | view-letters, eye |
| A section may stand free on the sheet [I46] | A cut for what is hidden from all sides, such as a wall between two ears, stands where there is room, with its letters. Its sizes start at the datums. If those are not in the cut, they start at the largest hole in it that another view locates, never at a line in the air | view-letters, eye |
| No specks | A stub of outline shorter than half its own width (0.25 mm) that ends in the open is a slip of the kernel and is left out. Short edges between two others stay | stray-line |
| Every cut face is hatched, and no line runs across it | Nothing stands in front of a cut face, so a line inside it is a mistake of the kernel and is removed | empty-section, line-in-section |
| Flats, keyways and splines on a shaft are shown in a cross-section | A free section below the place of the cut. The keyway has its length in the long view, its width and depth in the cross-section [B]. The depth is measured from the opposite side of the shaft, because that is how it is measured in the shop | eye |
| Small features get an enlarged detail | Tooth forms and anything too small to read; 1.5 to 10 times the scale of the sheet | view-size |
| Shafts, screws, nuts, keys, pins and washers are not sectioned [S, M] | They stay whole in assembly sections | eye |
| Neighbouring parts have different hatching [S, M] | Greedy colouring over angle and spacing. Thin parts are filled black. Hatching never leaves the cut area | hatching, eye |

## 4. Datums

Datums say where the part is held and where measuring starts. They matter even without tolerances, because they fix the
origin of every dimension.

| Rule | How it is done here | Check |
| --- | --- | --- |
| A is the surface with the best support, B the next, C the last [N, M] | A is the largest flat outside face. Then comes the main bore, if one is the origin of an axis, then the other faces by size | datums |
| Datums are surfaces that do a job in the assembly [G] | `mates.py` compares the parts. A bore or seat that carries a bearing comes first, then one that fits another part. `plan.mates` in the manifest names the partner | eye |
| Symmetric and round parts are dimensioned from their centre [N, B] | When the outline is round, or both halves are alike around a main bore, the sizes go across the middle. A screw hole that happens to be in the middle is not a main bore, and a screw hole is never a datum | datums |
| On turned parts A is the axis, B a shoulder or end face | The axis of the diameter that mates. Without an assembly: two equal seats either side of a shoulder, else the cylinder that holds the part best, by area and by length against diameter. For a hub or flange that is the bore | datums |
| The letter shows whether an axis or a surface is meant [G] | On the diameter dimension in line with its arrows, or on the size note of the bore: the axis. On a face or its extension line: the surface | eye |
| The letter points at the datum itself [G] | The leader ends on the circle of the datum diameter. A bore that no view shows round gets its letter at the wall in the section, or in its row of the hole table | datums |

## 5. Dimensions

| Rule | How it is done here | Check |
| --- | --- | --- |
| Every feature has a size and a location, each given once [T, E] | Sizes and positions come from recognised features of the solid | dimension-missing, duplicate-dimension |
| A size holds for what its view shows [E] | A window and a lug can both be 24 wide. When the view with the 24 shows only the lug, the window gets its own 24 in the view where it is seen. A wall that no view shows counts as hidden, even if another one at the same height has a size, unless it goes on in the same plane | needs-view, eye |
| One unmarked radius for inside corners, one for outside edges | `UNMARKED FILLETS: R3` and `UNMARKED ROUNDS: R1`. Every other radius has a leader at one of its arcs, with the number of places. Faces that run into each other count once. A radius that finds no place is listed as left to the CAD model | unclear-size |
| A hole is located in the view where it looks round [T, E] | Even when a hole in another face lines up with it and has the same coordinate | eye |
| From the datum, no chains [T, E]. Holes of one pattern belong together [B, L] | Faces and single holes are measured from the datum. In a pattern the first hole is measured from the datum and the next from the first one, because the spacing is what has to fit: `3X 20 (=60)` for equal steps. `dimension_style: baseline` turns this off. Ordinate dimensions take over when a side would get too crowded | crowding |
| Tangent points and intersections get no size [L] | An outline of arcs and tangent lines is given by the radii and the centres of the arcs. Where a line touches a circle is a result, not a size. The same holds for the sides of an ear that points to the centre. The end of a slope in a fillet is given when there is room for it | eye |
| Diameters stand where the cylinder is seen as a rectangle, holes where they are round [B] | Turned parts carry the diameters of bores as well as of the outside in the section. Small holes get a note at the circle. A boss that no view shows round gets its Ø in the section | dimension-missing |
| Dimension the view that shows the shape, not a hidden line [T, E] | A feature is dimensioned only in a view, section or detail in which it is visible. A hole that opens to the back belongs to the back view. If no planned view shows it, one is added (section 2), then a section wall is used, and the last resort is the note `HIDDEN IN ALL VIEWS` | needs-view |
| Outside the outline, on the side nearest to the feature, shortest nearest to the part | First line 10 mm from the part, then every 8 mm [B], or 7 mm when more than five stand above each other. Extension lines pass the dimension line by 2 mm. Two positions that would be less than 0.7 mm apart on paper [ISO 128] leave on opposite sides of the view. If that is not possible, the less important one is listed as left out. Lanes grow outwards, so that dimension lines never cross | dimension-spacing, text-on-geometry, dimensions-cross |
| Overall sizes are always there | In parentheses (reference) when they follow from other dimensions [T, I46], such as `(130)` for two R17 ends that are 96 apart. Left out when a diameter already says the same | dimension-missing |
| Pairs that are symmetric about a centre datum need one dimension | The distance across, centred on the axis | eye |
| A rib gets its thickness, a groove its width [B] | One side is located from the datum and the size is measured from there: 25 and 10, not 25 and 35. The same holds for a collar on a shaft. A side that is also the end of the part is left to the overall size, so that no chain closes | dimension-missing |
| Sizes that belong together stand together | Both sides of a rib or a groove are given in the same view | eye |
| Numbers are clean | Trailing zeros are dropped on metric sheets and kept on inch sheets | eye |
| Text never touches a line, an outline or other text | A number slides along its dimension line, moves to the other end, or takes the next lane. It also stays off the extension lines of other dimensions. No line runs into the circle of a balloon or the frame of a datum letter | text-overlap, text-on-line, text-on-geometry |
| A dimension line keeps clear of the outlines beside it | The first lane stands well outside of the view. By hand, or after other views were chosen, a line can end up closer than 3 mm to a parallel outline, or on it | dimension-on-outline |
| ISO: text above the line, turned with it. ASME: text in the broken line, always horizontal [M] | `standard` option | eye |

**When there is too much to say.** Complex printed or cast parts cannot be fully dimensioned on paper. The generator keeps
overall sizes, datums, holes and interfaces, leaves secondary locations to the CAD model, and prints the note
`LIMITED-DIMENSION DRAWING: GEOMETRY NOT DIMENSIONED HERE IS DEFINED BY THE CAD MODEL`. This is what professional
drawings of such parts do [J]. The checker reports it as `limited-dimension` and says what kind of features it is about.
`manifest.json` lists each one under `no_size`, so that you can add a size by hand (`dims`, see
[`PLAN_OVERRIDES.md`](PLAN_OVERRIDES.md)).

## 6. Holes, slots, rounds and chamfers

| Rule | Example | Notes |
| --- | --- | --- |
| Round features take Ø, arcs below half a circle take R [T] | `Ø61.8`, `4X R10` | |
| Equal features are grouped with a number, not with "TYP" [T, E] | `4X Ø9 THRU` | Counted on the whole part |
| Counterbores and countersinks in one callout | `4X Ø9 THRU` / `⌴ Ø15 ↧9` | Depth symbol before the depth. Bores with several steps list each step from the open face |
| Blind depth is the depth of the full diameter [M] | `Ø1.2 ↧1.5` | The drill point is not included. A rounded floor is: the depth runs to the flat of the floor, and the rounding gets its own `R` |
| `THRU` only when the bore leaves the material | `2X Ø23 ↧1.7` / `1 EACH END` | A hole in the wall of a hollow part is `THRU`. A lip in front of a closed recess is not: it gets its depth |
| Ring grooves in a face | `GROOVE Ø1.302 TO Ø1.504 ↧.052` | Inside and outside diameter, then the depth [T] |
| Recesses inside a bore | `Ø24 X 14 LONG` at the wall in the section, with its distance from the datum | Without a section the note says `INSIDE Ø24 X 14 LONG` |
| Holes on a circle | `6X Ø6.6 THRU` / `EQ SP ON Ø79 PCD` | Four holes in a square get linear dimensions, unless a bore, hub or round flange of a fair size is concentric with them [L]. Holes in line with each other, as in two flanges, read `6X Ø12 THRU` / `3 PLACES EQ SP ON Ø89 PCD` |
| Holes on both sides | `6 EACH END`, `BOTH ENDS`, `NEAR SIDE`, `FAR SIDE` | Different counterbores at the two ends are told apart. A blind pattern that exists only on the far side gets its own view |
| Threads | `12X M6 X 1 ↧14` | Only when a screw of the assembly sits in the hole, and always with a note to confirm it. Drawn with thick crests and thin roots, as three quarters of a circle from the end; the two lines are at least 0.7 mm apart and hatching runs to the thick one [I46] |
| Many holes | Hole table with tags A1, A2, B1 … and X, Y from a marked origin [T] | From 9 holes and 11 different coordinates. When the table would fill the sheet (about 100 rows on A3), sizes and counts are given, only the largest holes are located, and the sheet refers to the CAD model |
| Slots | `2X SLOT 9 X 22 THRU` | Width by overall length, located by the centre. A keyway on a shaft gets linear dimensions instead of a note |
| Chamfers | `2X 1.5 X 45°`, `1 X 45° ALL AROUND` | The short form only for 45° [T]. The number counts cuts, not faces: a chamfer that goes on around rounded corners is one, and one that closes a ring is `ALL AROUND`. Chamfers inside a bore count as well; at a small hole they stand in the callout of the hole, as a countersink |
| Other cones | `.100 X 20°`, `Ø20 TO Ø14 X 12 LONG` | A narrow cone by its length and angle to the axis, a long one by its two diameters [T] |
| Round notches across a wall | `4X R.130 X .060 DEEP` | Radius and depth from the end face [T] |
| Engraved lettering | no callouts | It falls apart into bores below 0.1 mm. The sheet refers to the CAD model for it |
| Teeth and splines | `10X PROFILE EQ SP` / `ROOT Ø7.14` / `FORM PER CAD MODEL` | With an enlarged detail that shows flank angle and radii |
| Stars and lobes made of arcs and lines | `5X R.094 CENTERED ON Ø.875` / `5X R.094 CENTERED ON Ø.750` / `JOINED BY TANGENT LINES` | Only when these lines describe the whole outline. Otherwise the form is left to the CAD model |
| Hexagon | `HEX 8 A/F` | Across flats. `HEX SOCKET` with a depth when it is internal |

## 7. Leaders

- They end with an arrow on an edge, or a dot on a surface.
- 30 to 75 degrees, never horizontal or vertical, never along the hatching [M, E].
- They do not cross each other, and cross a dimension line only when there is no other way. Check: leaders-cross.
- A radial leader points at the centre of the circle [M, B]. At an outside radius it comes from outside, at a fillet from the open side, not through the material.
- The arrow ends on a line that is drawn. Where a round end merges into the rest of the part, only the arc that can be
  seen carries the arrow. Check: leader-target.
- A leader never meets the arrow of a cutting plane, or the two read as one.
- A flag note has its number in a triangle, in the list of notes and at the end of a leader on the part [T].

## 8. Assembly drawing

- Fewest views that explain how it works: front, side, top and a picture [M].
- A section replaces the front view when one plane explains at least a third of the parts and leaves the outline whole. The parts
  that it cuts carry their item numbers there, so that the reader need not go to the exploded view to know them.
- The axes of shafts are drawn in all views.
- Every part of the model is there, once, at its own place. Two copies at the same place are a mistake in the model. Check:
  same-place.
- Only the sizes that someone needs to install the product: overall sizes, the main group of free mounting holes or slots with
  its distances or bolt circle, diameter and height of a shaft that sticks out [T].
- All of them stand in parentheses, with a note that says why: the detail sheets control the sizes [T]. No other part
  dimension appears here [S].

## 9. Exploded view and parts list

- Parts move apart along the axis on which they are assembled, in assembly order, with thin phantom lines [S, I]. Parts that
  share screws move along those screws.
- Thin rings such as washers and bearings move by about their own width, so that they do not stay hidden behind their neighbour.
- More than 70 parts: subassemblies move as one, and each subassembly that hides items gets its own exploded sheet.
- An item that stays hidden behind others gets one more view from another side, such as `SEEN FROM BELOW`. Check: balloons.
- Every item has one balloon, and every balloon has a row. Check: balloons, parts-list.
- Balloons stand in rows and columns outside the picture, leaders short and never crossing [M].
- Columns: item, quantity, part number, description, material. Made parts come first, biggest first. Bought parts say
  `PURCHASED` [S].
- Standard parts get no detail drawing; every other part gets one [S]. Check: detail-missing.

## 10. Notes and title block

- Notes are capitals, numbered from the top, and only say what the views cannot show [N].
- General notes hold what applies everywhere: units, projection, sharp edges, "do not scale" [T].
- Material and mass are stated per part. Mass is only calculated when the density of the material is known. Check: material.
- When a part gets a coating that adds thickness, the sheet says whether the sizes hold before or after it [T, P]. Option
  `coating`. Check: coating.
- The first row of the revision table is `INITIAL RELEASE` [N].
- Company and drawn-by are filled in, and every sheet number occurs once. Check: title-block, sheet-number.
- Only characters that the drawing font has. Check: glyphs.
- When a sheet cannot be drawn at all, the rest of the set is still made and the report says why. Check: generation-failed.

## 11. Tolerances

| Rule | How it is done here | Check |
| --- | --- | --- |
| No tolerance without a person who has accepted it | Suggestions wait in `review.json`. Only entries in the options are printed, and every sign of a tolerance on a sheet must belong to one | tolerance-not-approved |
| What was accepted is on the sheet | Each entry is handed out once, to the text that carries the size of its feature. One that finds no place is an error, never dropped | tolerance-missing |
| Limits are calculated, not typed | `limits.py`: ISO 286-1 from grade and fundamental deviation, ISO 2768-1 for lengths. The class stands with its limits, `Ø62 H7 (+0.030/0)`, so that the shop needs no table | tests |
| Class, limits, frame and roughness stand with the size they belong to | In the note at the leader, or in the dimension. A frame for an **axis** stands under the diameter. A frame for a **surface** points at the surface, away from the dimension line [I1101] | eye |
| A frame refers only to datums that are on the sheet | | tolerance-datum |
| Sizes that lead to a hole with a position tolerance are theoretically exact | They stand in a box, the pitch circle too: the zone sits there, so they have no tolerance of their own [I1101] | tolerance-exact |
| A box needs a tolerance zone or a datum of the same frame at each end | A size from an edge that the frame does not name keeps its tolerance: in a box nothing would limit it | position-datum |
| All other sizes fall under a general tolerance | Title block: `ISO 2768-m`, or the text of the person. Without one it says `NOT YET ASSIGNED` | general-tolerance |

Not done yet: a stack-up along a chain of sizes, tolerances in hole tables, material conditions, and limits for threads. See [`ROADMAP.md`](ROADMAP.md).

## 12. Changes made by hand

A person may change a finished sheet ([`EDITING.md`](EDITING.md)). The rules above hold for that sheet as well. These come on top:

| Rule | How it is done here | Check |
| --- | --- | --- |
| Shapes and numbers stay those of the model | There are no free lines, and a number cannot be typed over. A size that is added runs between places of the drawn part and is measured there | tests |
| What was taken off is said | The report names each size. If nothing else on the sheet gives it, the feature counts as without a size, too | taken-off, dimension-missing |
| A text that was rewritten is said when a number of the model is gone from it | | reworded |
| A change is done again when the set is drawn again, or reported | It is stored by the name of the mark and its place on the part | edit-lost |
| A tolerance typed by hand is accepted by the person who types it | It does not need a second approval. Tolerances that come from anywhere else still do | tolerance-not-approved |
