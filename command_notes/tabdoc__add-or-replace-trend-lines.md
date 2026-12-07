Prefer: tableau-cli analytics trend-line  (it builds the arguments for you; `tableau-cli analytics trend-line --help` shows its body)

# tabdoc:add-or-replace-trend-lines

## Use
Analytics > Trend Line, and removing it. Registered in the External API.
Writes `<trendline fit="linear" enabled="true" .../>` in every pane. Format (item 32, dashed orange): see below.

## Arguments that worked
- `worksheet`, `fit-type` (`linear|polynomial|log|exp|power`), `state` (`true` adds or replaces, `false` removes),
  `field-vector`: the two measure instances `["[ds].[sum:Unit Cost:qk]", "[ds].[sum:Total:qk]"]` (x then y).
- Calling again with another `fit-type` replaces the line (polynomial gets `degree="3"`); `state` false removed it.

## Preconditions
- A scatter of two continuous measures (x on Columns, y on Rows).

## Traps
- Other options (degree, confidence bands, force intercept zero, tooltips, per color) are `tabdoc:edit-trend-lines`
  (`degree`, `enable-confidence-bands`, `force-intercept-zero`, `enable-tooltips`, `exclude-color`); not run here.
- The result is `{}`: read the sheet's XML for `<trendline`.
- Format (CIS item 32, dashed orange): the Format > Lines pane is `set-sheet-style-*` on `elementTrendline`, scope
  `fsNone`, empty `element-instance-id`. `tableau-cli sheet style` refuses `elementTrendline`; run the raw commands. The line
  colour is `saStrokeColor`; `saColor` writes only `color`, which does not change the line.

## Example
    run tabdoc:add-or-replace-trend-lines {"worksheet":"S","fit-type":"linear","field-vector":["[ds].[sum:Unit Cost:qk]","[ds].[sum:Total:qk]"],"state":true} --show S
    run tabdoc:set-sheet-style-color {"sheet":"S","style-contexts":[{"element-instance-id":"","field-vector":[],"style-element":"elementTrendline","style-scope":"fsNone","style-class":"dcNormal"}],"style-attribute":"saStrokeColor","color":"#f28e2b"}
    run tabdoc:set-sheet-style-enum {"sheet":"S","style-contexts":[ same ],"style-attribute":"saLinePattern","value-string":"dashed"}
Stored in the pane's `<style-rule element="trendline">` (`stroke-color`, `line-pattern`, `line-pattern-only`).
Verified live: a dashed line with 4073 pixels of (242,142,43). No document import.
