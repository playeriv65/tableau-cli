# tabdoc:set-axis-reversed

## Use
Edit Axis > Scale > Reversed.
Registered in the External API, so `invokeCommand` runs it directly. Stored as
`<style-rule element="axis"><encoding attr="space" class="0" field=... reverse="true" scope="rows|cols" type="space"/>`.

## Arguments that worked
- `worksheet`: the sheet name (or `visual-id-pres-model`; one of the two).
- `fn`: the axis field instance, `[datasource].[sum:Total:qk]`.
- `axis-orientation`: `o-vert` for an axis on Rows, `o-horiz` for one on Columns.
- `duplicate-index`: `0`.
- `should-reverse-axis`: `true` / `false`.

## Preconditions
- The field is a continuous pill on Rows or Columns. In the shared session add `--show <sheet>`.

## Traps
- The CLI may report "Tableau showed a dialog: Edit Axis [...]" after the call (the guard closes it); the change is
  applied, check the XML.
- Read back with `get-axis-options` (`shouldReverseAxis`).

## Example
    run tabdoc:set-axis-reversed {"worksheet":"d5-scatter","fn":"[federated.1stationary0000000000000].[sum:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"should-reverse-axis":true}
Verified live: the saved XML holds `reverse="true"` and the render shows 0K at the top. No
document import.
