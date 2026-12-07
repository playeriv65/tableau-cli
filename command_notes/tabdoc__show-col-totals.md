# tabdoc:show-col-totals (Analysis > Totals > Show Row Grand Totals)

## Use
Toggles the grand total column on the right of a table: XML `<cols total="true">`. Run by
registry id, like tabdoc__show-row-totals.md (read it: same arguments, preconditions and traps; the menu label is the
reverse of the command name).

## Arguments that worked
- `{"worksheet": "<sheet>"}`, `--show <sheet>`.

## Preconditions
- As tabdoc__show-row-totals.md: a discrete dimension on Columns for the total to sum over.

## Traps
- Toggle: check `read xml` before running. Both commands are independent: both on gives `<rows total="true">` and
  `<cols total="true">`, and the corner shows a grand total of the grand totals.

## Example
    run tabdoc:show-col-totals {"worksheet":"Sheet 1"} --show "Sheet 1"
Verified live: on and off, render with the Grand Total column. The label is renamed by
`set-sheet-style-string` `saTotalLabel` (tabdoc__set-sheet-style-string.md).
