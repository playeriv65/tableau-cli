# tabdoc:add-reference-line

## Use
Analytics > Reference Line, Reference Band, Distribution Band, with their format (inventory tools
author-reference-line, author-reference-band, author-distribution-band, format-reference-line).
Registered in the External API.

## Arguments that worked
- `worksheet`, `reference-line-scope-type` (`per-table|per-pane|per-cell`), `field-vector`: the axis field instance
  `["[ds].[sum:Total:qk]"]`, `analytics-object-type`:
  - `average-reference-line`: `<reference-line formula="average" id="refline0" probability="95">`.
  - `constant-reference-line`: a `value="1700.0"` line at the axis' mid value.
  - `custom-reference-line`: an average line in the Edit dialog's form.
  - `custom-reference-band`: two lines, `formula="min"` and `formula="max"`, joined by `paired-id`.
  - `custom-distribution-band`: one element with `<reference-line-value percentage="60"/>` and `"80"` children.
  The answer holds `referenceLineId` (and `refLinePairedId` for a band): use them as the style id below.

## Format (`set-sheet-style-*`, contexts with `element-instance-id` = the line id, scope `fsNone`, class `dcNormal`)
- Line: `elementRefline`, `saStrokeColor` (color), `saStrokeSize` (int), `saLinePattern` (enum solid, dashed, dotted).
- Band: `elementRefBand` with the first line's id, `saFillColor`, `saStrokeColor`.
- Distribution band: `elementRefline` with its id, `saFillAboveColor`, `saFillBelowColor`.
- `tableau-cli sheet style`'s element list lacks `elementRefBand`: run the raw commands.

## Preconditions
- The axis field is on Rows/Columns as a continuous pill. In the shared session pass `--show <sheet>`.

## Traps
- Changing value, formula, label or tooltip after adding: `tabdoc:update-reference-line` is a no-op (see its note).
  The label stays the automatic one (Average, Minimum, 60% of Average ...).
- A shared-session crash came right after a `custom-distribution-band` call (the next call got a connection reset).
  In a private session on a clean sheet, and again after a reference line and a band, it did not crash; the trigger
  is unknown. Avoid it in the shared session.

## Example
    run tabdoc:add-reference-line {"worksheet":"S","analytics-object-type":"custom-reference-band","reference-line-scope-type":"per-table","field-vector":["[ds].[sum:Total:qk]"]} --show S
Verified live: band, lines and distribution band render with the formats set; the
saved XML holds the `refline` and `refband` style rules. No document import.
