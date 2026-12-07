# tabdoc:get-shelves

## Use
The pills on Rows, Columns, filters and the Marks card of a worksheet, each with its `shelfItemId`, `fn` and
encoding. Read-only. `read shelves <sheet>` runs it with the sheet shown and prints one line per shelf.

## Arguments that worked
- `visual-id`: `{"worksheet": "<sheet>", "dashboard": ""}` (the form the grouped commands use)
- Result: `shelves.shelfList[]` of `{shelfType, shelfItems[{shelfItemId, fn, encodingTypePresModel}]}`

## Preconditions
- It lists the SHOWN worksheet's shelves (for `encoding-shelf`, the active Marks card; select another card with
  `set-active-layer`). With `run`, show the sheet first (`goto-sheet`); `read shelves` shows it and restores the
  active sheet.

## Traps
- `shelfItemId` and pill indexes change after every edit: read again before the next drag.

## Example

    read shelves "Sheet 1"
