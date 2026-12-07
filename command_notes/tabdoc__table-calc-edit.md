Prefer: tableau-cli pill table-calc  (it builds the arguments for you; `tableau-cli pill table-calc --help` shows its body)

# tabdoc:table-calc-edit (and the table-calc-* dialog commands)

## Use
Edit Table Calculation on one pill: Compute Using, calculation type, Moving, Rank, secondary calculation. Use `tableau-cli pill table-calc`; raw sequence below.

## Arguments that worked
Command: `tableau-cli pill table-calc '{"shelf":"columns","field":"[<ds>].[cum:sum:Total:qk]","level":"secondary","calculation":"pct-total"}' --sheet <sheet>`
Keys: shelf rows|columns|encoding (+ encoding, pane), field, level primary|secondary, calculation
cumulative|window|diff|pct-diff|pct-value|pct-total|rank|pct-rank (`none` with level secondary removes it),
computeUsing rows|columns|table|table-column-precedence|row-in-pane|column-in-pane|pane|pane-column-precedence|
cell-in-pane|field (+ dimensions), atTheLevel, restartEvery, aggregation, previous/next/includeCurrent/nullIfIncomplete
(window), rankType competition|modified-competition|dense|unique, sortOrder asc|desc, includeAllPages.
Raw sequence the grouped command runs: `table-calc-edit {worksheet, shelf-selection-model:{shelfType,shelfPosIndices:[i]},
pane-spec}` opens the dialog on that pill; then `table-calc-change-type`, `table-calc-set-ordering-type`,
`table-calc-set-addressing-fields`, `table-calc-set-window-options`, `table-calc-set-rank-type`,
`table-calc-set-rank-sort-direction`, `table-calc-toggle-secondary-calc`, each with `calc-nesting-level`
primary|secondary; `table-calc-close {worksheet}` commits. `table-calc-get-compound-pres-model` reads the dialog.

## Preconditions
- The pill exists on that shelf; the worksheet is shown. Run the commands in this order; do not leave the dialog open.

## Traps
- Only this pill changes. Every edit renumbers the instance (`[win:sum:Total:qk:4]`): use `result.fields`.
- `sort-order` is `asc` or `desc`, not ascending. Window options need all five values; the grouped command defaults to
  Sum, previous 2, next 0, include current.
- Compute Using `field` needs `dimensions` (Specific Dimensions). Secondary calculation starts at Table (across)
  (`ordering-type="Rows"`).
- The grouped command does not close the dialog if a command fails in the middle.

## Example
`<table-calc aggregation="Sum" ordering-type="CellInPane" type="CumTotal"/>` + `<table-calc ordering-type="Table" type="PctTotal"/>`
on `[pcto:cum:sum:Total:qk:4]`; rank: `rank-options="Dense,Ascending" ordering-type="Field"`.
