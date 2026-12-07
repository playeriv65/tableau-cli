Prefer: tableau-cli map default-tool

# tabdoc:default-map-tool-selection

## Use
Choose the map toolbar's initial selection tool.

## Arguments that worked
`map default-tool` takes `tool` and optionally `dashboard` to target the view on a dashboard.
Use `--sheet` for the worksheet in either case. Supported tools are `pan-map`,
`rectangular-selection`, `radial-selection`, `lasso-selection` and `area-zoom`.

## Preconditions
The target worksheet is a map. When supplied, the dashboard must contain that worksheet.

## Traps
A dashboard's map viewpoint and the worksheet's own viewpoint store independent values.
The grouped command verifies the saved setting and reports whether it changed.

## Example

    map default-tool '{"tool":"radial-selection"}' --sheet "Sales Map"
