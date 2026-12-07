# tabdoc:toggle-dual-axis (use the pill menu's Dual Axis instead)

## Use
Dual Axis on a measure. The command that works is the pill context menu item
`Dual Axis` (`tabdoc:dual-axis`, not in the catalogue; `tableau-cli pill menu` runs it by its menu item id):

    tableau-cli pill menu {"shelf":"rows","field":"[ds].[min:Total:qk]","item":"Dual Axis"} --sheet <sheet>

## Arguments that worked
- The sheet has two measures on Rows (or Columns). `field` is the second one (the pill whose menu offers Dual Axis).
- Result, as the UI gives it: the shelf becomes `(a + b)`, `fold="true"` in the axis style, one pane per measure,
  and Measure Names on Color on every pane (legend "Measure Names"). The native path adds Measure Names by itself;
  the old XML tool did not.
- Then `tabdoc:set-axis-fold-state` with `synchronized` for Synchronize Axis (tabdoc__set-axis-fold-state.md).

## Preconditions
- Two continuous measures on the same shelf.

## Traps
- Raw `tabdoc:toggle-dual-axis` with `{"selectionType":"shelf-fields","objectIds":[<pill id>]}` merges the shelf into
  `(a + b)` and makes the panes, but writes no `fold`, no Measure Names, and ends in error 00BF554A: do not use it.
  Other selection shapes are no-ops. It needs an axis selection that no command can make.
- Running the pill-menu item again on a dual axis toggles the fold state; a later call may open the Edit Axis dialog
  (the guard closes it). Check the XML after each call.

## Example
Verified live: rows `(sum:Total + min:Total)`, the fold rule, three panes with
`<color column="[:Measure Names]"/>`, render with two axes and the Measure Names legend. No document import.
