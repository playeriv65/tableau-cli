Prefer: tableau-cli sheet style  (it builds the arguments for you; `tableau-cli sheet style --help` shows its body)

# tabdoc:clear-sheet-style-attributes (also borders and manual sizes through `tableau-cli sheet style`)

## Use
Format > Borders: row and column dividers, and Clear Manual Sizing (item 17). All of it runs
through `tableau-cli sheet style`, which sends `set-sheet-style-int|enum|color` and `clear-sheet-style-attributes`.
Replaces the old `format-borders` (XML) tool.

## Arguments that worked
Dividers: element `elementTableDiv`, row divider = scope `fsRows`, column divider = `fsColumns`; stored in
`<style-rule element="table-div">` with scope rows|cols:
- line on/off: `saLineVisibility`, type enum, `on` | `off`
- pattern: `saLinePatternOnly`, enum, e.g. `dashed`
- width: `saStrokeSize`, int; color: `saStrokeColor`, type color, `#ff0000`
- level: `saDivLevel`, int (header level the divider sits at)
Total and Grand Total borders: see CIS item 20 (`saBorderStyle` on `elementPane` / `elementHeader`, dataClass total).

Clear Manual Sizing (value null clears the attribute in those contexts):
- column cell width: `elementCell` + field + `saWidth`; row height of a row pill: `elementCell` + field + `saHeight`
- header width: `elementHeader` + field + `saWidth`; axis height: `elementAxis` + field + `saHeight`

## Preconditions
- The worksheet exists; clearing acts on the active sheet, and the grouped command shows the sheet for null values.

## Traps
- Pane min/max size (`resize-pane`) is not cleared by `saMinWidth` and the like (tried, unchanged). Set the pane
  back with `tabdoc:resize-pane` and `size: -1`.
- XML attribute names are the `sa...` names without the prefix, in lower case with dashes (`div-level`, `stroke-size`).

## Example
    tableau-cli sheet style {"formats":[{"contexts":[{"element":"elementTableDiv","scope":"fsColumns"}],"attribute":"saLineVisibility","type":"enum","value":"on"},{"contexts":[{"element":"elementTableDiv","scope":"fsColumns"}],"attribute":"saStrokeSize","type":"int","value":3},{"contexts":[{"element":"elementTableDiv","scope":"fsColumns"}],"attribute":"saStrokeColor","type":"color","value":"#ff0000"}]} --sheet d6-a

Verified live: the table-div rule held visibility, size, color, pattern and level; clearing
removed the header width, cell width and axis height rules; no document import.
