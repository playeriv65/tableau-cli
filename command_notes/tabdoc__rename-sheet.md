Prefer: tableau-cli sheet rename  (it builds the arguments for you; `tableau-cli sheet rename --help` shows its body)

# tabdoc:rename-sheet

## Use
Renames a worksheet, dashboard or story (the sheet tab's Rename).

## Arguments that worked
- `{"sheet": "Sheet 2", "new-sheet": "Renamed"}`; worked on a worksheet, a dashboard and a story.
- `set-active` is optional.

## Preconditions
- `sheet` is an existing sheet (the CLI refuses an unknown name).

## Traps
- A new name that another sheet already has returns success and changes nothing. The CLI refuses it first
  (rules `newSheetNameKeys`).
- Readback is `read sheets`; the sheet keeps its id.

## Example
    run tabdoc:rename-sheet {"sheet":"Sheet 2","new-sheet":"2 - Tables"}
