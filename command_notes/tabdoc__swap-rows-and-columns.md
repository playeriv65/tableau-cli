# tabdoc:swap-rows-and-columns

## Use
Worksheet > Swap Rows and Columns. Registered in the External API.

## Arguments that worked
- `worksheet`: the worksheet name (or `worksheet-pm` `{"sheetName": ...}`; exactly one).

## Preconditions
- The worksheet has pills on Rows or Columns. Works on an inactive worksheet.

## Traps
- Returns `{}`. It is a toggle: running it twice restores the layout. Read `read shelves <sheet>` afterwards.
- Axis settings stored per scope (`scope="rows"` formats) stay with the field; check them after the swap.

## Example
    run tabdoc:swap-rows-and-columns {"worksheet": "Sheet 2"}
    read shelves "Sheet 2"

Verified live: Rep on Columns and SUM(Total) on Rows became Rep on Rows and SUM(Total) on Columns, and
back on the second call. No document import in the bridge log.
