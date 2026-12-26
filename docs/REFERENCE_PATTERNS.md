# What the reference drawings teach

Before any code was written, published drafting guides and real production drawings were studied. This file records
what they have in common, with numbers, and how the generator was tuned to them. Use it when you have to decide how
something should look.

## Sources

| Key | Source | What it gave |
| --- | --- | --- |
| T | [tarkka: Engineering drawings, how to make prints a machinist will love](https://tarkka.co/2019/04/28/engineering-drawings-how-to-make-prints-a-machinist-will-love/), with its [checklist](https://tarkka.co/wp-content/uploads/2019/04/Drawing-Checklist.pdf) and [dimensioning reference sheet](https://tarkka.co/wp-content/uploads/2019/04/Dimensioning-Reference-Sheet.pdf) and four [example drawings](https://tarkka.co/wp-content/uploads/2019/04/Example-Drawings.zip) of a brake caliper, companion to the [reference video](https://www.youtube.com/watch?v=32CXeJVgiLA) | The machinist's 31-point checklist. Baseline before chain dimensions, hole tables, reference dimensions. How the author draws a piston, a cap, a body and their assembly |
| N | [NASA KSC-GP-435, engineering drawing practices, volume 1](https://ntrs.nasa.gov/api/citations/20205010487/downloads/KSC-GP-435_Vol1_RevH-Final-Signed.pdf) | Text sizes, view letters, note order, datum order, revision block |
| S | [NASA SSRI, engineering working drawing basics](https://s3vi.ndc.nasa.gov/ssri-kb/static/resources/Engineering+Working+Drawing+Basics.pdf) | Assembly drawings, balloons, parts lists, what is not sectioned |
| E | [Engineers Edge, fundamental drafting rules](https://www.engineersedge.com/drafting_fundamental_rules.htm) | Fifteen rules for dimensioning |
| M | [McGill engineering design: assembly drawings](https://www.mcgill.ca/engineeringdesign/node/642) and [dimensioning](https://www.mcgill.ca/engineeringdesign/node/639) | Line widths, hatching of neighbours, balloon layout, leader angles |
| I | [Iowa State, engineering graphics](https://iastate.pressbooks.pub/me270baughman/?p=717) | Exploded views with balloons, position of the isometric view |
| J | [NASA JPL, drawing of a 2.4 m reflector](https://uavsar.jpl.nasa.gov/resources/2.4m-CR-drawing.pdf) | A real "limited-dimension drawing" that refers to the CAD model |
| G | [Georgia Tech Research Institute, drafting standards](https://gtri.gatech.edu/pdfs/MSD_Drafting_Standards_for_GTRI_9_1_2011_updated_12_16.pdf) | Position of notes, revision block and datum symbols |
| F | [University of Florida, shaft clamp bracket](https://web.mae.ufl.edu/designlab/Lab%20Assignments/EML2322L-GD&T%20Shaft%20Clamp%20Bracket.pdf) | A small machined part with datums |
| U | [University of Illinois, drawing notes](https://courses.grainger.illinois.edu/me170/fa2019/Engineering_Drawing_Notes_B.pdf) | Choice of views, sections and conventions |
| H | [Fundamentals of Graphics Communication, chapter 9 outline](https://highered.mheducation.com/sites/dl/free/0072864583/132262/FGC_4e_Out_ch9.pdf) (McGraw-Hill) and [a university course chapter on dimensioning](https://portal.tpu.ru/SHARED/v/VGF/eng/Student/Tab1/CHAP9.pdf) | Spacing of dimension lines, length of extension lines |
| D | [draftsperson.net, metric sheet layout](https://blog.draftsperson.net/drawing-sheet-layout-metric/), [Wikipedia, ASME Y14.1](https://en.wikipedia.org/wiki/ANSI/ASME_Y14.1) | Sheet sizes, margins, zones |
| O | [Open Dynamic Robot Initiative, actuator hardware](https://github.com/open-dynamic-robot-initiative/open_robot_actuator_hardware) (BSD licence) | Production drawings **together with the STEP files they were made from**. The best test there is |
| B | N. D. Bhatt, *Engineering Drawing* (Charotar): chapters on lines, scales and dimensioning, auxiliary planes, and orthographic projection of machine parts | How the textbook that most Indian engineers learn from draws a part: position of use, centre lines, 8 mm between dimension lines, where diameters, holes and keyways are given |
| I46 | [SP 46:2003, engineering drawing practice for schools and colleges](https://law.resource.org/pub/in/bis/S01/is.sp.46.2003.pdf) (Bureau of Indian Standards), a digest of the Indian versions of ISO 128, ISO 129, ISO 5455 and ISO 6410 | Cutting planes, removed sections, threads, preferred scales, functional and auxiliary dimensions, equal spacing |
| L | [University of Toronto, interpretation of drawings](https://www.mie.utoronto.ca/wp-content/uploads/2016/10/MODULE-6-Interpreation-of-Drawings.pdf), [University of Florida, shaft clamp bracket](https://web.mae.ufl.edu/designlab/Lab%20Assignments/EML2322L-GD&T%20Shaft%20Clamp%20Bracket.pdf) and [dimensioning rules](https://web.mae.ufl.edu/designlab/Lab%20Assignments/EML2322L%20Dimensioning%20Rules.pdf), [sectional views of a flanged bearing](https://faculty.ksu.edu.sa/sites/default/files/module_10.pdf) | Four part drawings by people, with nearly all sizes. Rebuilt as models and drawn again, see below |
| P | ASME Y14.5-2009, paragraph 2.4.1 on plated and coated parts, as quoted in [this discussion](https://www.eng-tips.com/threads/before-or-after-plating-dimensions.201254) and [this one](https://eng-tips.com/threads/dimensions-apply-after-plating.256252) | The drawing says whether sizes hold before or after plating |
| I1101 | [The Geometrical Tolerancing Desk Reference, chapter 10](https://www.globalspec.com/reference/43801/203279/Chapter-10-Theoretically-Exact-Dimensions) and the [preview of ISO 1101](https://webstore.ansi.org/preview-pages/ISO/preview_ISO+1101-2012.pdf) | Tolerance frames. Sizes that lead to a toleranced position stand in a box and have no tolerance of their own |
| I286 | Tables of ISO 286 by [Miki Pulley](https://www.mikipulley.co.jp/en/resources/standards-fitting-tolerances) and [Simply Bearings](https://simplybearings.co.uk/shop/Info-Pages-ISO-Limits/c4746_4779/index.html), and the [general tolerances of ISO 2768](https://uk.misumi-ec.com/files/images/techblog/1_general-tolerances/tolerance-tables-according-to-ji.pdf) by Misumi | The limits in `limits.py` were compared with both tables. Six values differ from the second one, where the first agrees with `limits.py` |

The video itself could not be watched where this was built. The author's article, checklist, reference sheet and example
drawings stand in for it. Two of the example parts were rebuilt as models and drawn again, see below.

## Patterns that every good drawing shares

1. **One look tells you what it is.** A pictorial view in the upper right, the title in the lower right, nothing else that
   competes with the views.
2. **Few views, each with a job.** Turned parts: one view and one section or end view. Plates: one view and a thickness. Prismatic
   parts: two or three. A view that adds no new dimension is left out.
3. **Views are big, dimensions are tidy.** The scale is as large as the sheet allows. Dimension lines are evenly
   spaced, the first further from the part than the others are from each other.
4. **Everything starts at a datum, and the datum does a job.** The eye finds one corner or one axis from which all locations
   run. On good drawings it is a surface that touches another part: the journal of the pulley, the foot of a housing, the
   bore for a bearing.
5. **Holes are described once, completely.** Number, size, depth, counterbore, thread and pattern stand in one callout.
6. **Sections replace hidden lines.** As soon as something inside matters, the part is cut.
7. **Little features get their own detail**, such as the tooth of the 9 mm pulley in source O at 20:1.
8. **White space is intentional.** The views sit in the middle of the free area. Notes, tables and blocks sit at the edges.
9. **Assemblies tell a story, parts tell sizes.** The only sizes on an assembly drawing are the ones that someone needs to
   install it: overall sizes, mounting holes, the shaft. The author of source T puts all of them in parentheses.
10. **Exploded views follow the hand.** Screws leave first, along their axes, then covers, bearings, shafts.
11. **Notes that belong to one place are flagged.** The number stands in a triangle in the list and at the feature, such as
    "keep free of scratches" at a sealing face (T).

## Numbers

The middle column is what the sources state or show. The right column is what the generator does.

| Item | References | Used here |
| --- | --- | --- |
| Outline / thin line | 0.5 to 0.6 / 0.18 to 0.3 mm | 0.5 / 0.18 mm |
| Text height | 1.5 to 3.5 mm (N), 3.3 mm (O) | 2.5, 3 or 3.5 mm by sheet size |
| Gap between part and extension line | about 1 mm (M) | 0.8 mm |
| Extension line past the dimension line | 1 mm, 2 to 3 mm (H), about 3 mm (B) | 2 mm |
| First dimension line from the part | at least 10 mm (H) | 10 mm |
| Spacing of dimension lines | at least 6 or 7 mm (H), 8 mm (B), about 10 mm (O) | 8 mm, 7 mm with more than five in a stack |
| Lines of a thread | at least 0.7 mm apart (I46) | 0.7 mm |
| Leaders | at an angle (M), at least 30 degrees to the line they touch (B) | 30, 45, 60 or 75 degrees preferred |
| Scale of a tooth detail | 20:1 beside a 4:1 view (O) | 1.5 to 10 times the sheet scale |

## Test against human drawings

Two parts of source O were drawn by a professional and, from the same STEP file, by this generator.

**Transmission pulley AT3 T10, centre** (human: A4, 4:1; generator: A4, 5:1)

| Feature | Human | Generator |
| --- | --- | --- |
| Tip and root diameter | Ø9.14, Ø7.14 | Ø9.14, ROOT Ø7.14 |
| Journals | Ø3.99 (2×), Ø5.5 | 2X Ø3.99, 2X Ø5.5 |
| Lengths | 19 overall, 2 and 2.5 at the ends | (19), 14, 14.5, 16.5, 0.5, 2.5 |
| Centre hole | Ø1.2, 1.5 deep | Ø1.2 ↧1.5 |
| Chamfers | 4 × 0.2 | 4X 0.2 X 45° |
| Tooth detail | 50°, R0.5 | DETAIL D 10:1, 50° BETWEEN FLANKS, R0.5 |
| Datum A | on the journal diameter | on the journal diameter |

**Motor shaft** (human: A4, 3:1; generator: A4, 4:1)

| Feature | Human | Generator |
| --- | --- | --- |
| Diameter, length | Ø3.99, 33.4 | Ø3.99, 33.4 |
| Flats | from 1.5 to 6, 3.4 across | 1.5, 6, SECTION C-C 3.4 |
| Chamfers | 0.2 | 2X 0.2 X 45° |

The author of source T publishes prints, not models. **Piston and bore cap of the brake caliper** were modelled from the
numbers on these prints and then drawn by the generator, on ANSI B, ASME, inches.

| Feature | Human | Generator |
| --- | --- | --- |
| Piston: diameter, length | Ø1.187, .600 | Ø1.187, .600 |
| Bore | .40 deep, wall .035 | Ø1.117 ↧.400 |
| Notches | 4X, R.13, .06 deep | 4X R.130 X .060 DEEP |
| Rounding inside, slope outside | R.06, 20° over .10 | R.060, .100 X 20° |
| Section | turned by 45°, so that it misses the notches | through the notches |
| Bore cap: flange, length | Ø1.560, .125, (.375) | Ø1.560, .125, .375 |
| Star pocket | 5X R.094 on Ø.875 and on Ø.750, .250 deep | the same, JOINED BY TANGENT LINES, .250 |
| Groove for the seal | Ø1.504, .101 wide, .050 to .054 deep, in a detail | GROOVE Ø1.302 TO Ø1.504 ↧.052 |
| Undercut and chamfers | .03 wide, 2X .04 X 45° | .030 WIDE X Ø1.170, 2X .040 X 45° |
| Thread | 1 1/4-18 UNEF-2A | Ø1.250. The thread was not in the model |

**Four textbook parts** (source L) were modelled from the numbers on the prints. Before they were drawn, every sheet of the examples
passed all checks. The comparison still found six mistakes of a kind that no check looked for:

| Part | On the human drawing | What the generator did at first | Now |
| --- | --- | --- | --- |
| Diamond flange | 2 × R17, Ø64, 96, (130), two views | Coordinates of the four tangent points as well, and a third view | The same sizes as the human, two views |
| Flanged bearing | Diameters in the section, limits on the bore | A stray line across a cut face, datum A on the thin collar | Line removed and checked for, datum A on the bore |
| Shaft clamp bracket | Four holes in a square: .50 and 1.00 | `EQ SP ON Ø1.414 B.C.`, because a small hole sits in the middle | Linear dimensions |
| Valve housing | 3 × 120°, 6 × Ø.470, R.500, Ø.750 at the back | A column of heights for tangent points and corners, no Ø for the hidden boss | `3 PLACES EQ SP ON Ø3.500 B.C.`, Ø.750 in the section |

The pitch circle of the valve housing is not on the print. It was measured from the picture, so only the way of dimensioning
was compared there.

What the human added and the generator does not decide: tolerances, fits for the bearings, roughness, and material. The first
three can be suggested by an AI review and are printed when a person accepts them ([`AI_REVIEW.md`](AI_REVIEW.md)). Material is asked for, because it is not in the STEP file.

A complete robot from the same source (56 different parts, 345 in total) is the stress test: every made part gets a sheet
without errors, and the exploded views open the hips and the body down to the last screw.

## Mistakes that were made on the way, so that you do not repeat them

- **Trusting a sheet because it looks tidy.** The first version passed all its own checks. Rebuilding a print of source T and
  comparing the two line by line still found blind bores called THRU, depths that were short by the rounding of the floor,
  and tapers and notches that were missing without a word. When you change `features.py`, do this comparison again.
- **Taking equal solids for solids at the same place.** Some systems save every copy of a screw as a solid of its own, at its
  final place. The first version recognised them as one part, which is right, and drew them all on top of each other, which is
  not. The volume, centre and inertia of all instances together must agree with the file.
- **Dimensioning projected lines.** It looks fine on a box and fails on every real part. Work from recognised features.
- **Dimensions to things nobody can see.** Test visibility in the view before you place a dimension.
- **More views to be safe.** Every extra view forces a smaller scale. Three small views are worse than one large view and a
  section.
- **Full circles from rounded corners.** The kernel can return a complete circle for a short arc. Trust the parameters of
  the edge, not the curve.
- **Counting split faces.** A chamfer that the CAD system cut into two halves is still one chamfer.
- **Four holes in a square are not a bolt circle**, even though a circle goes through them, and even when a small hole is in the middle.
- **Sizes for points that follow from others.** Every corner of an outline looks like a feature. The end of a tangent line is not one.
- **Explosion by "blow everything outward".** Parts must leave along the axis on which they are assembled, or the picture is
  useless for assembly.
