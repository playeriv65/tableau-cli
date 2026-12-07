Prefer: tableau-cli sheet style  (it builds the arguments for you; `tableau-cli sheet style --help` shows its body)

# tabdoc:set-sheet-style-color|int|string on a dashboard or story (Format > Dashboard / Story)

## Use
Dashboard and story formatting: shading, title, subtitle, text, story point caption.

## Arguments that worked
- `sheet`: the dashboard or story name (not `dashboard`). `style-contexts`: one
  `{"styleElement":E,"styleScope":"fsNone","styleClass":"dcNormal","fieldVector":[],"elementInstanceId":""}`.
- E -> saved `style-rule element`: `elementDashboard` -> `dashboard`, `elementDashTitle` -> `dash-title`,
  `elementDashSubtitle` -> `dash-subtitle`, `elementDashText` -> `dash-text`; story: `elementStoryboard` -> `storyboard`,
  `elementStoryPointCaption` -> `story-point-caption`.
- Verified: `set-sheet-style-color` `saBackgroundColor` / `saColor` with `color`; `set-sheet-style-int` `saFontSize`
  with `value-int`; `set-sheet-style-string` `saFontFamily` with `value-string`. Each wrote its `<format attr=...>` in
  `<style>` of `read xml <board>`.

## Preconditions
- The board exists. The title rule only matters when the title is shown (`tabdoc:show-storyboard-title`).

## Traps
- The old MCP tool wrote `element="table"` for the dashboard; Tableau's own command writes `dashboard`.
- Not tried: `saFontWeight`, `saFontStyle`, `saTextAlign` (names are in the enum), clearing a format.

## Example
    run tabdoc:set-sheet-style-int '{"sheet":"d7-dash","style-attribute":"saFontSize","value-int":20,"style-contexts":[{"styleElement":"elementDashTitle","styleScope":"fsNone","styleClass":"dcNormal","fieldVector":[],"elementInstanceId":""}]}'

## Grand Total label (CIS 13, batch n2)
`style-attribute` `saTotalLabel` renames "Grand Total" (Analysis > Totals label): `style-contexts` one context
`{"element-instance-id":"","field-vector":[],"style-element":"elementWorksheet","style-scope":"fsNone","style-class":"dcNormal"}`,
`value-string` `Overall`. Stored `<style-rule element="worksheet"><format attr="total-label" value="Overall"/>`; the
render shows "Overall" on the total row and the total column. `elementHeader` and `elementTable` store the same
attribute on their own element; use `elementWorksheet`. Clear: `clear-sheet-style-attributes` (`--show <sheet>`) with
the same context and `style-attributes` `["saTotalLabel"]`.
