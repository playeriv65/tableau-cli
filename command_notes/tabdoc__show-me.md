# tabdoc:show-me

## Use
Applies a Show Me chart type to a worksheet for chosen fields. Includes treemaps and symbol maps.

## Arguments that worked
- Treemap: worksheet, `show-me-command-type` treemap, `datasource` the internal name
  (`<datasource-id>`), `field-vector`
  `["[<datasource-id>].[none:Item:nk]", "[<datasource-id>].[sum:Total:qk]"]`.
  Result: Total on size and color, Item on text.
- Types: text heat spot-table bar-horiz bar-stack bar-side bar-measure o-line qi-line o-area qi-area circle
  circle-side gantt scatter scatter-matrix histogram maps filled-maps pies dual-bar-line dual-line bullet treemap
  bubble box-plot.

## Preconditions
- The datasource is its internal name (`read datasources`), not its caption.

## Traps
- `field-vector` takes `[datasource].[instance]` names. Plain `["Item","Total"]` fails with HTTP 500 and an empty message.
- Show Me reports success when the type does not apply and leaves the sheet as it was: read the shelves back.
- Symbol maps require a field with a geographic role.

## Example
    run tabdoc:show-me @showme.json
    read shelves Renamed
