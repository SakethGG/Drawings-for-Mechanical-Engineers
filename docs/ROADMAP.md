# Roadmap

## Next: tolerances

They were left out on purpose, so that views, datums and dimensions could be made right first. The code is prepared: every
dimension is a record with axis, value, kind and view, every feature knows its type, and every sheet has datums.

Suggested order:

1. **General tolerances.** A field for the title block (`ISO 2768-mK`, `ISO 22081`, or an ASME decimal block). One option, one line.
   This alone makes simple parts ready to quote.
2. **Fits.** Shafts and bores that touch a bearing, bush or another part. `mates.find_fits` already finds these contacts, with
   the partner and the clearance in the model, and uses them to choose datums. Suggest a class such as `H7` or `k6` from a table, mark it as
   a suggestion, and let the person confirm it in the web form.
3. **Roughness per surface**, together with the fits.
4. **Position of hole patterns** that bolt two parts together: calculate the free clearance from screw and hole, and split it
   between the two parts.
5. **Form and run-out** on turned parts with a bearing seat, against datum A.
6. **Stack-up check** along each axis of the assembly.

Rules that must hold: a tolerance is never invented silently, every suggested one is listed for approval, and
`qa.py` gets a check for each step (questions 24 to 31 in [`REVIEW_CHECKLIST.md`](REVIEW_CHECKLIST.md)).

Where it goes: `Dims` in `part_sheet.py` creates the texts, `view.dim` and `view.callout` draw them. A dimension needs new
fields for upper and lower limits. Feature control frames need a new primitive next to `_datum_symbol` in `view.py`.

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
