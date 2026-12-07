Prefer: tableau-cli axis range  (it builds the arguments for you; `tableau-cli axis range --help` shows its body)

# tabdoc:set-axis-range-start (and set-axis-range-end)

## Use
Edit Axis > Range > Fixed, start and end. `set-axis-range-end` is the same with `max-value`.
Stored as `<encoding attr="space" ... min="0.0" max="1.05" range-type="fixed" scope="rows" type="space"/>` in the
axis style rule.

## Arguments that worked
- `fn`: the axis field instance `[datasource].[sum:Total:qk]`.
- `axis-orientation`: `o-vert` for an axis on Rows (vertical), `o-horiz` for Columns.
- `duplicate-index`: `0`.
- `min-value` / `max-value`: the number as a string, `"0"`, `"1.05"`.
- `worksheet`: the sheet name (or `visual-id-pres-model`).
- Result `{"setAxisDataValueResult": "set-axis-data-value-result-success"}`. A non-number gives
  `...-parse-failure` and leaves an error dialog behind (the next image export closes it and fails once).

## Preconditions
- A continuous pill on Rows or Columns. A fixed start or end sets `range-type="fixed"` by itself.

## Traps
- Prefer `tableau-cli axis range` (both ends, dialog closed, read back); see tabdoc__set-axis-range-end.md.
- Order: set the end first, then the start. Start `0` then end `1.05` on a fresh axis once left `min` at the data
  minimum (3109.44) and `max` null; end first then start stored both. Read `read xml <sheet>` after.
- `tabdoc:clear-axis-ranges {"worksheet": ...}` returns the axis to automatic (removes the range encoding).
- A range narrower than the data clips the marks (bars of thousands filled the pane with 0 to 1.05).

## Example
    run tabdoc:set-axis-range-end   {"fn":"[ds].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"max-value":"1.05","worksheet":"Sheet 2"}
    run tabdoc:set-axis-range-start {"fn":"[ds].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"min-value":"0","worksheet":"Sheet 2"}

Verified live: XML `min="0.0" max="1.05" range-type="fixed"`; the render clipped as expected.
