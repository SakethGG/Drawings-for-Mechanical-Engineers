# Roadmap

## Tolerances

Done: general tolerances, fits, limits for single sizes, roughness, position, form, orientation and run-out. An AI model or an agent suggests them, a
person accepts them, and the checker compares the sheet with what was accepted. See [`AI_REVIEW.md`](AI_REVIEW.md).

Next, in this order:

1. **Stack-up** along each axis of the assembly, worst case and statistical. The contacts from `mates.find_seats` give the chain.
2. **Thread classes** (`M6-6H`), with the same approval.
3. **Tolerances in hole tables**, and position tolerances with maximum material condition.
4. **Split the room between screw and hole** over both parts when they are bolted together. Today the page only says how much room there is.

A rule that must hold: a tolerance is never printed silently. Every suggested one is listed for approval, and `qa.py` gets a check for each step.

## Other ideas

- Weld symbols for welded assemblies, and bend tables with flat patterns for sheet metal.
- Broken views for long parts of constant section.
- Offset sections, whose cutting plane steps sideways to pass through holes on different lines, and half sections.
- Ribs that are cut lengthwise left without hatching, as textbooks ask for.
- Company templates: own title block, logo and drawing number rules.
- Reading product and manufacturing information (PMI) from STEP AP242, when the designer has put it there.
- A comparison with the last revision that fills in the revision table and marks what has changed.
- Direct import of native CAD files. Today they have to be exported as STEP first.
- Login and user accounts, before the web interface is put on a public network.
