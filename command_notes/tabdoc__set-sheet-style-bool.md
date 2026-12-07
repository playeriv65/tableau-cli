Prefer: tableau-cli sheet style  (it builds the arguments for you; `tableau-cli sheet style --help` shows its body)

# tabdoc:set-sheet-style-bool

## Use
Boolean Format pane / header settings:
- Hide Field Labels for Rows / Columns (checklist item 15): `saDisplayFieldLabels` false.
- Show Header off for an axis (item 46, e.g. A5 84, A7 22): `saDisplayHeader` false on `elementAxis` + the axis field.
- Show Header off for a discrete header (item 46, A7 59): `saDisplayHeader` false on `elementLabel` + the dimension
  (the pill menu's Show Header does the same; see tabdoc__show-header.md).

## Arguments that worked
- `sheet`, `style-attribute`, `bool` (true/false), `style-contexts` as in tabdoc__set-sheet-style-enum.md.
- Hide Field Labels: contexts `[{"style-element": "elementWorksheet", "style-scope": "fsColumns"},
  {"style-element": "elementWorksheet", "style-scope": "fsRows"}]` (empty `field-vector`, empty `element-instance-id`),
  attribute `saDisplayFieldLabels`, `bool` false. Stored `<style-rule element="worksheet"><format
  attr="display-field-labels" scope="cols" value="false"/>`; the "Rep" label above the column headers disappears.
- Axis header: `[{"style-element": "elementAxis", "style-scope": "fsRows", "field-vector": ["[ds].[sum:Total:qk]"]}]`,
  `saDisplayHeader`, `bool` false. Stored `<style-rule element="axis"><format attr="display" field=... value="false"/>`;
  the axis labels and ticks disappear (the axis title stays unless blanked).
- Discrete header: `[{"style-element": "elementLabel", "style-scope": "fsColumns", "field-vector": ["[ds].[none:Rep:nk]"]}]`,
  `saDisplayHeader`, `bool` false. Stored `<style-rule element="label"><format attr="display" field=... value="false"/>`.
- Bridge `tableau-cli sheet style` takes `type: "bool"`, `value: false`.

## Preconditions
- The field is on the sheet. Works on an inactive worksheet.

## Traps
- A discrete header is `elementLabel`, not `elementHeader`: `elementHeader` + `saDisplayHeader` is stored
  (`<style-rule element="header">`) but changes nothing in the render.
- `enum` with `value-string` `false` writes the same XML for these attributes, but use the bool command.
- The XML Tableau writes has no `scope`/`class` for these display flags; the render still honors them.
- Hiding the axis header does not remove the axis title; blank it with `set-axis-title`.

## Example
```json
{"namespace": "tabdoc", "command": "set-sheet-style-bool", "parameters": {"sheet": "Sheet 1",
  "style-contexts": [{"element-instance-id": "", "field-vector": [], "style-element": "elementWorksheet",
                      "style-scope": "fsColumns", "style-class": "dcNormal"}],
  "style-attribute": "saDisplayFieldLabels", "bool": false}}
```
Verified live: XML and renders for all three uses, in the saved .twbx too.
