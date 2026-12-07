# tabdoc:set-axis-fold-state

## Use
Synchronize Axis for a dual axis: the "Synchronize dual axes" box of Edit Axis.
`axis-fold-state` is `synchronized` (both axes share one range), `folded` (a dual axis, not synchronized) or `none`.
Stored as `synchronized="true"` on the axis `encoding attr="space" fold="true"`. Read back with `get-axis-options`
(`axisFoldState`).

## Arguments that worked
- `worksheet`, `fn` (the SECOND measure's instance, the one the dual-axis pill carries, e.g.
  `[ds].[min:Total:qk]`), `axis-orientation` `o-vert`, `duplicate-index` 0, `axis-fold-state` `synchronized`.

## Preconditions
- The sheet is already a dual axis (make it one with `tableau-cli pill menu` item `Dual Axis`, see
  tabdoc__toggle-dual-axis.md).

## Traps
- `tabdoc:synchronize-axis` is not the way: it needs an axis selection, and node selections have no native command
  (see tabdoc__synchronize-axis.md).
- `none` removes the fold rule but leaves Rows as `(a + b)`; it does not undo the dual axis.
- The CLI may report "Tableau showed a dialog: Edit Axis [...]"; the change is applied.

## Example
    run tabdoc:set-axis-fold-state {"worksheet":"d5-line","fn":"[federated.1stationary0000000000000].[min:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"axis-fold-state":"synchronized"}
Verified live: XML `synchronized="true"`, `get-axis-options` answers `synchronized`, the render
shows both axes 0 to 2100. No document import.
