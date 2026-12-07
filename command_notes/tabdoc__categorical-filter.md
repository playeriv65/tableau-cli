Prefer: tableau-cli filter categorical, tableau-cli filter top, or tableau-cli filter condition

# tabdoc:categorical-filter

## Use
Filter a dimension to members (the Filter dialog's General tab) and the Top tab (top or bottom N by a measure).
Creates the filter when the field has none; the field instance need not be in the view.
Use `tableau-cli filter categorical` to set the member selection and `tableau-cli filter top` to set the limit.
Use `tableau-cli filter condition` for comparisons with an aggregated field.

## Arguments that worked
- `worksheet`, `global-field-name` (`[<ds>].[none:Region:nk]`, a date part such as `[<ds>].[yr:OrderDate:ok]`)
- `filter-update-type`:
  - `filter-replace` + `filter-values: ["East","West"]`: keep exactly these; `exclude: true` = Exclude these;
  - `filter-add` / `filter-remove` + `filter-values`: add or drop members of the current selection;
  - `filter-delta` + `filter-add` and `filter-remove`: both in one call;
  - `filter-all`: Select All (`exclude: false` too: `exclude` keeps its last value otherwise).
- `aggregation` (Top tab) is one of: sum, average, min, max, std-dev, std-dev-p, var, var-p, count, count-d, median,
  attr, none, percentile, quart1, quart3, skewness, kurtosis, collect, covar, covarp, corr (date parts such as year,
  qtr, month, day and the trunc-* values are accepted too, for date fields).
- Members are plain strings (`"2016"` for a year); the XML stores them quoted.
- `filter-values` are captions: a member with an alias is accepted only by its alias (the raw value, with or without
  `\%`, gives `invalid-filter-values`); a member without one only by its raw value, `%` included, unescaped.
  The saved XML escapes `%` and backslash with a backslash (`member='"3P\% leaders"'`); the CLI read-back unescapes it.
- Top N: `filter-update-type: filter-all`, `exclude: false`, and
  `categorical-filter-limit-update: {"filterLimitType":"by-field","sortEnd":"top"|"bottom","limitCountExpression":"5",
  "columnName":"[Total]","aggregation":"sum"}`. XML: `<groupfilter function="end" end="top" count="5">` over
  `<groupfilter function="order" expression="SUM([Total])" direction="DESC">`. Set `filterLimitType` `none` to drop the limit.
- Condition by field: `categorical-filter-condition-update: {"filterConditionType":"by-field","fn":"[Total]",
  "aggregation":"sum","expressionOp":"op-greater","dataValue":"r:4:0:1000"}`. Set `filterConditionType` to `none`
  to clear the condition.

## Preconditions
- Works on an inactive worksheet. The filter is a pill on the Filters shelf; `tableau-cli filter remove` removes it.

## Traps
- `columnName` is the column in brackets, `[Total]`: `[<ds>].[Total]` made the call return nothing and left no filter,
  `Total` failed with HTTP 500.
- `filter-add` and `filter-remove` read `filter-values`, not their own lists (their own lists only in `filter-delta`);
  with the lists alone the call fails with "Unable to complete action". `filter-clear` fails the same way.
- Bottom N keeps `direction="DESC"` in the XML; that is how Tableau writes it.
- `filter-all` resets the member selection. To update a limit while keeping an explicit member selection, use
  `filter-delta` with empty `filter-add` and `filter-remove` lists.
- A call with invalid members can report `parameterError` and still commit a partial selection. Validate first
  with the same parameters and `auto-commit: false`.

## Example

    run tabdoc:categorical-filter '{"worksheet":"Sheet 1","global-field-name":"[<ds>].[none:Region:nk]","filter-update-type":"filter-replace","filter-values":["East","West"]}'
    run tabdoc:categorical-filter '{"worksheet":"Sheet 1","global-field-name":"[<ds>].[none:Region:nk]","filter-update-type":"filter-all","exclude":false,"categorical-filter-limit-update":{"filterLimitType":"by-field","sortEnd":"top","limitCountExpression":"2","columnName":"[Total]","aggregation":"sum"}}'
