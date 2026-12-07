Prefer: tableau-cli sheet position-annotation  (it builds the arguments for you; `tableau-cli sheet position-annotation --help` shows its body)

# tabdoc:update-area-annotation

## Use
Move or resize an existing worksheet area annotation. The grouped command is
`sheet position-annotation` and returns the rectangle Tableau reports.

## Arguments that worked
Pass `visual-id-pres-model: {"worksheet": "<name>"}`, `uid`, `page-number`
and `region-rect: {"x": 100, "y": 20, "w": 180, "h": 35}`. Coordinates are in
view pixels. `get-annotations` returns the annotation ID, page number and rectangle.

## Preconditions
The worksheet must be visible and rendered. The grouped command activates it
temporarily and restores the previous sheet.

## Traps
The native handler requires `visual-id-pres-model`, even though the catalogue
lists `worksheet` as an alternative. Conversion to data coordinates can round an edge.

## Example

    tableau-cli sheet position-annotation '{"id":3,"x":100,"y":20,"w":180,"h":35}' --sheet "Sales by Region"
