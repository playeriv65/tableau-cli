Prefer: tableau-cli axis ticks

# tabdoc:set-major-tick-mark-spacing

## Use
Edit Axis > Tick Marks > Major > Fixed spacing. Full notes: tabdoc__set-major-tick-mark-state.md.

## Arguments that worked
`fn`, `axis-orientation`, `duplicate-index` 0, `tick-mark-spacing-data-value` as a string (`"0.1"`), `worksheet`.

## Preconditions
A continuous pill on Rows or Columns.

## Traps
It stores `major-spacing` only. Run `set-major-tick-mark-state` with `ticks-manual` first: `ticks-automatic` afterwards
removes the spacing.

## Example
    run tabdoc:set-major-tick-mark-spacing {"fn":"[ds].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"tick-mark-spacing-data-value":"0.1","worksheet":"Sheet 2"}
