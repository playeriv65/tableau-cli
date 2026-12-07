# tabdoc:set-zone-style-border-color  (also -background-color and set-zone-style-padding)

## Use
Layout pane Border, Background and Padding of a zone.

## Arguments that worked
- `dashboard`, `zone-id`, `color`: "#ff0000". It also writes border-style solid and width 1 when the zone had none.
- `tabdoc:set-zone-style-background-color` writes `background-color`; `#00000000` is None.
- `tabdoc:set-zone-style-padding {zone-id, style-attribute: saPadding, value-int: 12}` writes `padding` (inner
  padding; `saMargin` is outer padding; sides: `saPaddingTop|Right|Bottom|Left`).
- Rendered: red 1 px border and yellow background on a text box.

## Preconditions
- The zone exists. `-border-style` and `-border-width` exist too (not run live).

## Traps
- 1 undo step per call.

## Example
    run tabdoc:set-zone-style-background-color '{"dashboard":"Dashboard 1","zone-id":3,"color":"#ffff99"}'
