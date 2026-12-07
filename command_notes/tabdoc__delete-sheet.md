Prefer: tableau-cli sheet delete  (it builds the arguments for you; `tableau-cli sheet delete --help` shows its body)

# tabdoc:delete-sheet

## Use
Deletes a worksheet, dashboard or story (the sheet tab's Delete).

## Arguments that worked
- `{"sheet": "Story X"}` and `{"sheet": "Dash X"}`: both gone from `read sheets` at once, no dialog.
- `{"sheet": "Sheet 1"}`: the empty start sheet goes too, as long as another sheet exists (verified 2026-11-18).
- Optional: `delete-orphans`, `prompt-delete-sheets-with-viz-in-tooltip`.

## Preconditions
- The sheet exists (the CLI refuses an unknown name).

## Traps
- Not tried: deleting the last sheet, or a worksheet a dashboard uses.

## Example
    tableau-cli sheet delete {} --sheet "Sheet 1"
