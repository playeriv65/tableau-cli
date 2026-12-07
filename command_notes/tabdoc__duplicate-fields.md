Prefer: tableau-cli field menu  (it builds the arguments for you; `tableau-cli field menu --help` shows its body)

# tabdoc:duplicate-fields

## Use
The Data pane field menu's Duplicate item (checklist item 77): adds a calculated copy of a field, named
`<caption> (copy)`, so one sheet can color or format it differently. Not in the command catalogue and unknown to
`invokeCommand` (Tableau registers it with the Data pane menu); run it through `tableau-cli field menu`.

## Arguments that worked
- `tableau-cli field menu --datasource <name>`: `{"field": "[Country]", "item": ["Duplicate"]}`. The menu item's own
  parameter is `field-vector=["[<datasource>].[Country]"]`.
- Result `{"menu": "", "selected": []}` (Duplicate has no radio group); read the copy back from the data source
  document.

## Preconditions
- A dimension or measure of the data source. Data source change: use a private session if the shared one refuses.

## Traps
- The copy is a calculation: `<column caption="Sales (copy)" name="[Sales (copy)_<number>]" role="measure">` with
  `<calculation class="tableau" formula="[Sales]"/>`. A dimension keeps its `semantic-role` and type
  (`Country (copy)`, `[Country].[ISO3166_2]`). The internal name has a random number suffix; use the caption.
- Each call adds another copy (`(copy) (2)`), there is no dedup.

## Example
`tableau-cli field menu {"field":"[Sales]","item":["Duplicate"]}` then read
`GET /v0/workbook/datasources/<id>/document`.
