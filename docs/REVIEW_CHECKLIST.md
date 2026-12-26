# Review checklist

Go through this list for every set, with the sheets open at a readable zoom. The left part follows the 31-point checklist
that machinist and author tarkka published with the
[reference video](https://www.youtube.com/watch?v=32CXeJVgiLA)
([checklist](https://tarkka.co/wp-content/uploads/2019/04/Drawing-Checklist.pdf)).

**Code** means that `mechdraw/qa.py` or the way the sheet is built takes care of it. Glance at it.
**You** means that no program can judge it. Look at it properly.

## Every detail sheet

| # | Question | Who |
| --- | --- | --- |
| 1 | Is it the right projection method, and does the symbol in the title block agree? | Code |
| 2 | Are hidden lines shown where they help and left out where they clutter? | You |
| 3 | Are tangent edges off, unless they make the shape clearer? | Code |
| 4 | Does every feature appear in true size in at least one view? A sloping portion needs an auxiliary view | You |
| 5 | Does every feature have a size **and** a location? The list `no_size` in `manifest.json` names those that have none | Code, then you |
| 6 | Is the part fully defined without a dimension that is given twice? | Code, then you |
| 7 | Is nothing dimensioned to a hidden line? | Code |
| 8 | Do round and symmetric features have centre lines or centre marks? | Code |
| 9 | Do dimension lines not cross each other? | Code |
| 10 | Are dimensions outside the outline? | Code |
| 11 | Are repeated features given as a number (`6X`), without an unclear "TYP"? | Code |
| 12 | Are the overall sizes there, in parentheses when they follow from others? | Code |
| 13 | Is it Ø on cylinders and holes, and R on fillets and short arcs? | Code |
| 14 | Do the datums sit on the surfaces that locate the part in the assembly? | You |
| 15 | Do the dimensions start where a machinist would clamp and measure? | You |
| 16 | Is the material on the sheet? | You: ask the person |
| 17 | Are coating and colour on the sheet, and what must be masked? Do the sizes hold before or after coating (option `coating`)? | You: ask the person |
| 18 | Do sealing or sliding surfaces need a special finish or "no scratches"? A flag note says it at the surface | You: ask the person |
| 19 | Is there a note about sharp edges? | Code (title block) |
| 20 | Must the part be marked with its number? | You: ask the person |
| 21 | Are threads right? They are inferred from the screws that sit in the holes | You: ask the person |
| 22 | Is there anything a machinist would have to ask? | You |
| 23 | Is the sheet easy to read at the size at which it will be printed? | You |

## Tolerances

An AI review ([`AI_REVIEW.md`](AI_REVIEW.md)) suggests answers to 24, 25, 27, 29 and 31. The person decides.

| # | Question | Who |
| --- | --- | --- |
| 24 | Do critical dimensions have a tolerance? | You: suggest, the person decides |
| 25 | Are non-critical tolerances as loose as they can be? | You: suggest, the person decides |
| 26 | Do the decimals of size and tolerance match? | Code |
| 27 | Do the general tolerances suit the part and the process? | You: suggest, the person decides |
| 28 | Was the tolerance stack-up of the assembly checked? | The person. Nothing here does it |
| 29 | Are geometric tolerances there where form or position matters? | You: suggest, the person decides |
| 30 | Do they refer to basic dimensions? | Code |
| 31 | Are critical surfaces called out with their roughness? | You: suggest, the person decides |

## Assembly and exploded sheets

| Question | Who |
| --- | --- |
| Does every item have a balloon and a row, and does every quantity agree with `inspect`? | Code |
| Is every part of the model there, and at its place? | You: compare with the CAD model |
| Does the assembly drawing give what an installer needs: overall sizes, mounting holes, shaft diameter and height? | Code, then you |
| Can you see how the product works from the assembly sheet? | You |
| Do the parts come apart in the order and direction in which they are assembled? | You |
| Are balloons next to the part they mean, and do their leaders end on it? | You |
| Are bought parts marked `PURCHASED`, with a name that can be ordered? | You: names come from the CAD file |
| Is every made part a separate drawing? | Code |

## The set

| Question | Who |
| --- | --- |
| 0 errors in `qa_report.md`? | Code |
| Is each warning fixed or handed to the person in plain words? | You |
| Do company, project, names, revision and date look right on every sheet? | You |
| Was every tolerance on the sheets accepted by the person, and does the title block say `NOT YET ASSIGNED` where nobody has decided? | Code |
| Does the person know that a competent engineer has to approve the set? | You |
