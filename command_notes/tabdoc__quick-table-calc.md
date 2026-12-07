# tabdoc:quick-table-calc

## Use
Pill menu > Quick Table Calculation (Running Total, Difference, Percent Difference, Percent of Total, Rank,
Percentile, Moving Average, YTD Total, Compound Growth Rate, Year Over Year Growth, YTD Growth) on ONE pill.
The command is not in the catalogue; run it through `tableau-cli pill menu` (it runs the menu item by
its registry id).

## Arguments that worked
`tableau-cli pill menu '{"shelf":"columns","field":"[<ds>].[sum:Total:qk]","item":"Running Total"}' --sheet <sheet>`;
a Marks card pill: `{"shelf":"encoding","encoding":"text","pane":0,"field":"[<ds>].[sum:Total:qk]","item":"Percent of Total"}`.
`item` is the menu label (case ignored). The menu command is `tabdoc:quick-table-calc quick-table-calc-type="run-total"
shelf-selection-model={...}`; types run-total, difference, pct-diff, pct-total, rank, pct-rank, moving-avg, ytd, cgr,
y-over-y, ytd-growth.

## Preconditions
- The pill is on Rows, Columns or a Marks card of the shelf and the worksheet is the shown one (the grouped command shows it).

## Traps
- Only the clicked pill changes: SUM(Total) on Columns became `[cum:sum:Total:qk]` while the same field on Label stayed
  `[sum:Total:qk]` (the old MCP tool changed every pill of the field).
- The pill's field instance changes name (`cum:`, `pcto:`, `win:`, `rank:`, a `:N` suffix after later edits): read the
  new name from `read shelves`, or from the grouped command result of `table-calc`.
- Default Compute Using is Table (down) (`ordering-type="Columns"`); edit it with `tableau-cli pill table-calc`.

## Example
Columns pill SUM(Total) -> Running Total gives `<table-calc aggregation="Sum" ordering-type="Columns" type="CumTotal"/>`.
