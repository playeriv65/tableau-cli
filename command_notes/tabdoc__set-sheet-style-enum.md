Prefer: tableau-cli sheet style  (it builds the arguments for you; `tableau-cli sheet style --help` shows its body)

# tabdoc:set-sheet-style-enum

## Use
Format pane lines: Grid Lines and Zero Lines on or off, as the Format > Lines
controls do. Same command family as the Format pane font and border controls (`set-sheet-style-color|int|string`).
Stored as `<style-rule element="gridline|zeroline"><format attr="line-visibility" scope="rows|cols" value="off"/>`.

## Arguments that worked
- `sheet`: worksheet name.
- `style-attribute`: `saLineVisibility`; `value-string`: `off` (or `on`).
- `style-contexts`: a list of `{"element-instance-id": "", "field-vector": [], "style-element": "elementGridline",
  "style-scope": "fsRows", "style-class": "dcNormal"}`. One context per element and scope: `elementGridline` and
  `elementZeroline`, scopes `fsRows` (lines of the Rows axis, horizontal) and `fsColumns`.
- The bridge `tableau-cli sheet style` (`POST /v0/bridge/worksheets/{id}:style`) takes the same thing as
  `{formats: [{contexts: [{element, scope, fields}], attribute, type: "enum", value}]}` and fills the rest.

## Preconditions
- None beyond the worksheet existing; works on an inactive worksheet. Clearing a value
  (`clear-sheet-style-attributes`) acts on the active sheet.

## Traps
- Gridlines and zero lines are separate elements: "Grid Lines: None" and "Zero Lines: None" are two contexts.
- Scope matters: `fsRows` and `fsColumns` are stored as separate `scope="rows"` / `scope="cols"` formats; set both
  to remove all lines.
- `line-visibility` is an enum, not a bool: `value-string` `off`/`on`.
- MCP `format-worksheet-style` rejects `line-visibility`; use the command or the grouped command.

## Example
```json
{"namespace": "tabdoc", "command": "set-sheet-style-enum", "parameters": {"sheet": "Sheet 1",
  "style-contexts": [{"element-instance-id": "", "field-vector": [], "style-element": "elementGridline",
                      "style-scope": "fsRows", "style-class": "dcNormal"}],
  "style-attribute": "saLineVisibility", "value-string": "off"}}
```
Verified live: saved .twb holds the gridline and zeroline rules for rows and cols.
