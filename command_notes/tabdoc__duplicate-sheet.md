Prefer: tableau-cli sheet duplicate  (it builds the arguments for you; `tableau-cli sheet duplicate --help` shows its body)

# tabdoc:duplicate-sheet

## Use
Duplicates a worksheet, dashboard or story. Returns `{"newSheet": "<name>"}`.

## Arguments that worked
- `sheet-pm`: `{"sheetName": "<existing sheet>"}` (a plain string is "type mismatch")
- `activate-new`: false keeps the active sheet; `display-name`: optional name of the copy.
- Live: `Sheet 1` gave `Sheet 1 (2)`, again `Sheet 1 (3)`. The copy is placed right after the original, so the
  second copy of `Sheet 1` sits before the first.

## Preconditions
- The sheet exists: an unknown name hangs the call (invokeCommand times out, likely an error dialog).
  Check the name against the sheet lists first.

## Traps
- 1 undo step; the first call after opening took about 3 s, later ones about 0.2 s.
- The copy equals the original except name and uuid. Worksheets, dashboards and stories all work.

## Example
    tableau-cli sheet duplicate {}   (route /v0/bridge/sheets/{id}:duplicate, result {sheet: "Sheet 1 (2)"})
