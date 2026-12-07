# tabdoc:quick-sort

## Use
The toolbar's sort buttons: sorts the innermost dimension of the view by the measure on the other axis. Ascending
and descending are one command with `sort-order`.

## Arguments that worked
- `worksheet`: sheet name; `sort-order`: `asc` | `desc`
- Result: `<shelf-sorts><shelf-sort-v2 dimension-to-sort=... direction="DESC" measure-to-sort-by=... shelf="rows"/>`
  in the worksheet XML (a different record from the Sort dialog's `<computed-sort>`).
- `tabdoc:clear-sorts {worksheet}` removes it.

## Preconditions
- A dimension and a measure on opposite shelves. Works on an inactive worksheet.

## Traps
- `quick-sort-ascending` and `quick-sort-descending` take no arguments and fail with "Internal Error ... 6EA18A9E"
 ; use `quick-sort` with `sort-order`.
- Running it again with the same order keeps the sort (it does not toggle).

## Example

    run tabdoc:quick-sort '{"worksheet":"Sheet 1","sort-order":"desc"}'
