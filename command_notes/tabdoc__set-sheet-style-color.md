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
    tableau-cli sheet style '{"formats":[{"contexts":[{"element":"elementMark"}],"attribute":"saMarkColor","type":"color","value":"#4e79a7"}]}' --sheet "Sheet 1"

## Trend line and reference line formats (batch d5)
Line colors are `saStrokeColor`, not `saColor`. `elementTrendline` (dashed orange, item 32), `elementRefline` and `elementRefBand`: see tabdoc__add-or-replace-trend-lines.md and tabdoc__add-reference-line.md.
