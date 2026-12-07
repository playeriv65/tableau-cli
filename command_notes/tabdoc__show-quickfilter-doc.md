Prefer: tableau-cli filter range or tableau-cli filter relative-date  (it builds the arguments for you; `tableau-cli filter range --help` shows its body)

# tabdoc:show-quickfilter-doc

## Use
Show Filter of a pill: adds the field as a filter (a dimension: categorical, a measure or continuous date:
quantitative, "all values") and shows its card.

## Arguments that worked
- `worksheet`, `global-field-name` (`[<ds>].[sum:Total:qk]`), `membership-target`: `filter`
- Result: `<filter class="quantitative" column=... included-values="in-range"/>` and a pill on the Filters shelf.
- `tabdoc:hide-quickfilter-doc` with the same arguments hides the card and keeps the filter.

## Preconditions
- None; works on an inactive worksheet.

## Traps
- The filter it makes has no values yet; set them with `tableau-cli filter range` or `tableau-cli filter relative-date`.

## Example

    run tabdoc:show-quickfilter-doc '{"worksheet":"Sheet 1","global-field-name":"[<ds>].[sum:Total:qk]","membership-target":"filter"}'
