# Claude notes

@AGENTS.md

- For any request to make, change or check drawings, use the `cad-drawings` skill in `.claude/skills/`.
- To look at a sheet, run `python -m mechdraw look OUT PAGE` and open the PNG with the Read tool. On A2 and larger
  sheets, also look zone by zone (`--zone A1-C4`), because small text is lost when a full sheet is scaled down.
- `draw` prints progress on stderr and needs roughly 20 seconds for a small assembly and several minutes for one with
  hundreds of parts. Run large files in the background and read the last line of the log.
- When a sheet is wrong, prefer an override in the options file (`parts.<id>.plan`) over a code change. Change the code
  when the same problem would appear on other parts as well.
