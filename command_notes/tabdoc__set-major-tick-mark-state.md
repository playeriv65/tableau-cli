Prefer: tableau-cli axis ticks

# tabdoc:set-major-tick-mark-state (and -spacing, -origin, -units, set-minor-tick-mark-*)

## Use
Edit Axis > Tick Marks: major tick marks automatic, fixed or none, and the fixed spacing. Same arguments as `set-axis-range-start`; only the value key differs.

## Arguments that worked
- `set-major-tick-mark-state`: `tick-mark-state` = `ticks-automatic` | `ticks-manual` | `ticks-None`. Returns `{}`.
- `set-major-tick-mark-spacing`: `tick-mark-spacing-data-value` = `"0.1"` (string). Result `set-axis-data-value-result-success`.
- `fn`, `axis-orientation`, `duplicate-index`, `worksheet`: as in tabdoc__set-axis-range-start.md.
- Not tried: `-origin` (`tick-mark-origin-data-value`), `-units` (`tick-spacing-units`, date axes), the minor variants.

## Preconditions
- A continuous pill on Rows or Columns.

## Traps
- Spacing alone stores `major-spacing="0.1"` and `major-origin="0.0"`; the state is a separate command.
- `ticks-None` stores `major-show="false"` and the axis labels disappear from the render.
- `ticks-automatic` removes `major-spacing` and `major-origin` again (the fixed spacing is lost): set the state first,
  the spacing after.

## Example
    run tabdoc:set-major-tick-mark-state   {"fn":"[ds].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"tick-mark-state":"ticks-manual","worksheet":"Sheet 2"}
    run tabdoc:set-major-tick-mark-spacing {"fn":"[ds].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"tick-mark-spacing-data-value":"0.1","worksheet":"Sheet 2"}

Verified live: XML `major-spacing="0.1" major-origin="0.0"`; `ticks-None` adds `major-show="false"`;
`ticks-automatic` drops the spacing.
