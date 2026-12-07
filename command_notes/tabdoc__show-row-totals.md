Prefer: tableau-cli sheet totals  (it builds the arguments for you; `tableau-cli sheet totals --help` shows its body)

# tabdoc:show-row-totals (Analysis > Totals > Show Column Grand Totals)

## Use
Toggles the grand total row at the bottom of a table. Not in the catalogue: it is run by
registry id (`UNREGISTERED_COMMANDS`). The menu labels are the reverse of the command names: `show-row-totals` is
"Show Column Grand Totals" (a Grand Total row, XML `<rows total="true">`); `show-col-totals` is "Show Row Grand Totals"
(a Grand Total column, XML `<cols total="true">`, see tabdoc__show-col-totals.md).

## Arguments that worked
- `{"worksheet": "<sheet>"}`; `--show <sheet>` on `run`.

## Preconditions
- A discrete dimension on the shelf the total sums over (a text table: Rep on Rows, Region on Columns, SUM(Total) on Text).

## Traps
- It is a toggle: it takes no on/off argument. Read `<rows total=...>` / `<cols total=...>` in `read xml` first and run
  the command only when the state differs from the wanted one.
- Not in the shared session until the session is restarted from a main that has the entry.

## Example
    run tabdoc:show-row-totals {"worksheet":"Sheet 1"} --show "Sheet 1"
Verified live: on and off, XML `<rows total="true">` and the render (bold Grand Total row).
No document import.
