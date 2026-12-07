Prefer: tableau-cli filter range or tableau-cli filter relative-date  (it builds the arguments for you; `tableau-cli filter range --help` shows its body)

# tabdoc:create-quantitative-filter-store

## Use
First step of the range and relative date filters (the Filter dialog's store). Returns `quantitativeFilter`
(with `filterStoreId`) and `relativeDateFilter`, the models the apply commands take back. Prefer
`tableau-cli filter range` and `tableau-cli filter relative-date`, which run the whole sequence.

## Arguments that worked
- `global-field-name`: `[<ds>].[none:Total:qk]`, `[<ds>].[sum:Total:qk]`, `[<ds>].[none:OrderDate:qk]`; `worksheet`.
- Then `tabdoc:load-quantitative-filter-range {quantitative-filter}` (required: without it the apply fails with
  error 8AAD339E), then
  - range: `tabdoc:apply-quantitative-filter-dialog {quantitative-filter, quantitative-filter-dialog-range:
    {isMinOpen, isMaxOpen, minValue, maxValue (plain numbers as text), included: "include-range"}}`;
  - relative date: `tabdoc:apply-relative-date-filter {relative-date-filter: <the model with dateRangeType
    (curr|todate|last|next|lastn|nextn), datePeriodType, rangeN>, commit-edits: true}`.
- `apply-quantitative-filter-range` is the command underneath; it wants typed values (`r:4:0:1000`) and the
  same load step. The dialog command converts plain numbers.

## Preconditions
- The field instance must already be in the worksheet, else "bad value: global-field-name": run
  `tabdoc:show-quickfilter-doc {worksheet, global-field-name, membership-target: "filter"}` first (it adds the filter
  and its card; `hide-quickfilter-doc` removes the card and keeps the filter).

## Traps
- `tabdoc:launch-filter-dialog` crashed Tableau (the process ended); do not call it. Dropping a measure on the Filters
  shelf (`drop-on-shelf` onto `filter-shelf`) only answers `doDropUiAction: true` and adds no filter.
- `get-quantitative-domain` needs `visual-id-pres-model`; without it Tableau shows an error dialog.

## Example

    tableau-cli filter range '{"field":"[<ds>].[sum:Total:qk]","min":1000,"max":7000}' --sheet "Sheet 1"
    tableau-cli filter relative-date '{"field":"[<ds>].[none:OrderDate:qk]","range":"lastn","period":"year","count":2}' --sheet "Sheet 1"
