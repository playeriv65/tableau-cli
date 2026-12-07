Prefer: tableau-cli sort field

# tabdoc:sort

## Use
Sort a dimension of a worksheet: the Sort dialog's result (alphabetic, data source order, by a measure, manual)
and its Clear. `sort-dialog-sort` takes the same arguments and also works without the dialog open.
For the toolbar sort button use `tabdoc:quick-sort`; for a manual order use `tableau-cli sort manual`.

## Arguments that worked
- `global-field-name`: the field instance, `[<ds>].[none:Region:nk]`
- `worksheet`: sheet name
- `sort-by`: `alpha` | `data-source-order` | `field` | `manual`; `sort-order`: `asc` | `desc`
- by a measure: `sort-by` `field`, `sort-measure-name` `[<ds>].[Total]` (the column, not the instance),
  `aggregation` `sum` | `average` | ... (the Sort dialog's Aggregation list)
- Text pill descending alphabetic: `sort-by` `alpha` gives `<alphabetic-sort ... direction="DESC"/>`; a date pill
  (`[<ds>].[yr:OrderDate:ok]`) with `sort-by` `data-source-order` gives `<natural-sort ... direction="DESC"/>`.
- `clear-sort` true: clears the sort (the field's sort becomes the default again)
- Result in the worksheet XML: `<computed-sort column=... direction="DESC" using="[<ds>].[sum:Total:qk]"/>`;
  `<manual-sort>` for manual; none after a clear.

## Preconditions
- Works on an inactive worksheet. Running it again with the same arguments changes nothing.

## Traps
- `global-field-name` is the instance name of the pill (`yr:OrderDate:ok`), not the column. Undoable (`tabdoc:undo`).
- `sort-by` `manual` with `data-value-caption-list` fails with HTTP 500 (any `dataValue` form tried: plain,
  quoted). `sort-by` `manual` with `sort-range-list` `[{"sortRangeValueStart":0,"sortRangeValueEnd":0}]` starts a
  manual sort in the domain's order; `tableau-cli sort manual` does that and the reordering.
- `set-default` true writes the field's default sort (Data pane); leave it out for a worksheet sort.
  `tableau-cli field set '{"field":"[Region]","defaultSort":{"sortBy":"field","direction":"desc","sortField":"[Total]","aggregation":"sum"}}' --datasource <name>`
  does it from the first worksheet and writes `<default-sorts><computed-sort column="[Region]" .../>` (live). Manual order
  fails natively and `clear-default-sort` leaves the default in place, so the grouped command offers neither.

## Example

    run tabdoc:sort '{"global-field-name":"[<ds>].[none:Region:nk]","worksheet":"Sheet 1","sort-by":"field","sort-order":"desc","sort-measure-name":"[<ds>].[Total]","aggregation":"sum"}'
