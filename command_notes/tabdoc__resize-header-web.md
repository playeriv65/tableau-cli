# tabdoc:resize-header-web (also resize-cell-web, resize-pane, resize-axis-region)

## Use
Worksheet sizes: header, cell, axis and pane sizes. Pixel sizes
in, `<format attr="width|height" field=...>` rules out. Run with `run --show <sheet>`.

## Arguments that worked
All take `visual-id-pres-model: {"worksheet": "<sheet>", "dashboard": ""}`; `worksheet` alone fails with
"missing: visual-id-pres-model".
- `resize-header-web {size, is-x-axis, fn}`: header of the discrete pill `fn` (`[ds].[none:Rep:nk]`). `is-x-axis` false
  = row header width (`<style-rule element="header"><format attr="width" field=fn value="140">`); true = column header height.
- `resize-cell-web {base-coord, size, is-x-axis, is-folded}`: `is-x-axis` true, `base-coord` 0: cell width of the
  measure column 0 (`element="cell"` width on `[sum:Total:qk]` = 90); false: row height of the row pill (`height`
  on `[none:Rep:nk]` = 30).
- `resize-pane {base-coord, size, is-x-axis, is-folded}`: pane `minwidth`/`maxwidth` (or heights) in pixels.
  Resizing one dimension also fixes the other at its computed size (width 1206 appeared); `size: -1` returns one
  dimension to automatic.
- `resize-axis-region {size-delta, is-x-axis, is-folded}`: axis height (`is-x-axis` true) by a delta; the axis
  `height` of `[sum:Total:qk]` went 65 to 85 for delta 20, and an explicit row height (18) was written for Rep.

## Preconditions
- The worksheet is shown (`run --show`).

## Traps
- `resize-header-region` (the desktop drag, with `region-point`) fails with "Go to Support ... Internal Error" at
  every point tried (x 0..140, y 0..50, both axes). Not supported; resize-header-web writes the same rule.
- Clear Manual Sizing: `tabdoc__clear-sheet-style-attributes.md`.

## Example
    run --show d6-a tabdoc:resize-header-web {"visual-id-pres-model":{"worksheet":"d6-a","dashboard":""},"size":140,"is-x-axis":false,"fn":"[federated.1stationary0000000000000].[none:Rep:nk]"}

Verified live: the rules above in the saved worksheet XML, no document import.
