Prefer: tableau-cli pill change  (it builds the arguments for you; `tableau-cli pill change --help` shows its body)

# tabdoc:change-aggregation

## Use
Right-click menu of a pill on a shelf: a measure's aggregation or a date's level, in place.

## Arguments that worked
`{"aggregation": "average", "shelf-selection-model": {"shelfType": "rows-shelf", "shelfPosIndices": [0]}}`
(nested keys use the structure's jsonName). Live: sum -> average -> median; year -> qtr (`yr` -> `qr`).
- measures: sum, average, median, count, count-d, min, max, std-dev, std-dev-p, var, var-p, attr, none
- dates: year, qtr, month, day, week, weekday, month-year, mdy (discrete); trunc-year, trunc-qtr, trunc-month,
  trunc-week, trunc-day (continuous); none (exact date)
- menu extras: percentile with `percentile-param`, `calendar-type-enum` (ISO 8601 week-based years)
Registry id 21fc011294a8ad (`UNREGISTERED_COMMANDS` in tableau_data_pane.py).

## Preconditions
- The worksheet is shown. `shelfPosIndices` is the pill's index among get-shelves' `shelfItems` of that shelf; for
  a Marks card pill also `paneSpec`, after set-active-layer.

## Traps
- invokeCommand answers "Unknown command"; it runs by registry id through the Frida forwarding.
- Not every value fits every pill (the pill's menu lists what applies). Read the pill back from get-shelves:
  the `tableau-cli pill change` does and fails when the pill did not change.
- 1 undo step. The instance name changes (`[sum:Sales:qk]` -> `[avg:Sales:qk]`).

## Example
    tableau-cli pill change '{"field":"[ds].[sum:Sales:qk]","shelf":"rows","aggregation":"average"}'
