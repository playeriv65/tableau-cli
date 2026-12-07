Prefer: tableau-cli axis range  (it builds the arguments for you; `tableau-cli axis range --help` shows its body)

# tabdoc:set-axis-range-end

## Use
Edit Axis > Range > Fixed end. Full notes: tabdoc__set-axis-range-start.md.

## Arguments that worked
`fn`, `axis-orientation` (`o-vert` | `o-horiz`), `duplicate-index` 0, `max-value` as a string (`"1.05"`), `worksheet`.

## Preconditions
A continuous pill on Rows or Columns.

## Traps
- `tableau-cli axis range '{"field":"[ds].[sum:Total:qk]","axis":"rows|columns","min":0,"max":1000}' --sheet S` sets
  the end, then the start, closes the Edit Axis dialog Tableau opens after each (a dialog left open committed the
  data's own minimum or maximum over the typed value: ranges came out as 89 or 438.37), reads the fixed range back
  and repeats up to 3 times. Checked: 0 to 500, -100.5 to 4000, then only max 3500 or only min 50 keep the other end.
Set the end before the start (see the start note). A non-number returns `set-axis-data-value-result-parse-failure`.

## Example
    run tabdoc:set-axis-range-end {"fn":"[ds].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"max-value":"1.05","worksheet":"Sheet 2"}
