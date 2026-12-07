Prefer: tableau-cli dashboard add-sheet  (it builds the arguments for you; `tableau-cli dashboard add-sheet --help` shows its body)

# tabdoc:add-sheet-to-dashboard

## Use
Drags a worksheet onto a dashboard. Like the UI it also adds the sheet's legends (a color legend becomes its own
zone `type-v2="color"` with `param` = the field). Returns `{"zoneId": N}` of the sheet's zone only.

## Arguments that worked
- `dashboard`, `worksheet`, `add-as-floating`: true = Floating (offset, about 33300x33250), false = Tiled (fills the
  dashboard, legend in a fixed-width column beside it).
- `tabdoc:set-add-sheet-is-floating {"is-floating": true}` is the Layout pane's Tiled/Floating default for later
  drops; the call above sets the placement itself, so it is not needed.
- Legend only: `tabdoc:show-legend-on-dashboard {dashboard, worksheet, zone-param: "<field of the legend>",
  legend-type: color|shape|size|highlight|map, show-legend: bool}`. A second call with true adds a second legend
  zone; false removes the first one.

## Preconditions
- Worksheet and dashboard exist. A sheet already on the dashboard is not added again: the call answers `{}`.

## Traps
- Remove a legend with `tabdoc:hide-zone` on its zone id while the dashboard is shown (`run --show <dashboard>`).
- Zone sizes read 0 until the dashboard has been shown once.

## Example
    run tabdoc:add-sheet-to-dashboard '{"dashboard":"Dashboard 2","worksheet":"Sheet 1","add-as-floating":true}'
