Prefer: tableau-cli dashboard move-zone  (it builds the arguments for you; `tableau-cli dashboard move-zone --help` shows its body)

# tabdoc:move-and-resize-zones

## Use
Layout pane Position and Size of zones, several in one call.

## Arguments that worked
- `dashboard`; `zone-position-and-size-update-list`: `[{"zoneId":3,"x":100,"y":100,"w":500,"h":400}]`.
- The numbers are pixels of the dashboard size. Live on 1000x800: x 100, y 100, w 500, h 400 read back as
  x=10000 y=12500 w=50000 h=50000 in the XML's 1/100000 units.

## Preconditions
- A floating zone; Tableau lays tiled zones out again.

## Traps
- Not the XML's 1/100000 units: XML value = pixels * 100000 / dashboard size.
- 1 undo step.

## Example
    run tabdoc:move-and-resize-zones '{"dashboard":"Dashboard 1","zone-position-and-size-update-list":[{"zoneId":3,"x":100,"y":100,"w":500,"h":400}]}'
