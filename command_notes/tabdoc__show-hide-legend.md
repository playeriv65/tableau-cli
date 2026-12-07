Prefer: tableau-cli sheet legend  (it builds the arguments for you; `tableau-cli sheet legend --help` shows its body)

# tabdoc:show-hide-legend

## Use
Hide or show a legend (color, shape, size, highlight, map) of a worksheet, as the legend's Hide Card and Show
Legend do. Replaces the legend part of the old `set-worksheet-cards`, which
could not hide a legend.

## Arguments that worked
- `worksheet`: worksheet name (no `visual-id-pres-model` needed).
- `legend-type`: `color`, `shape`, `size`, `highlight` or `map`.
- `legend-names`: `["[ds].[none:Rep:nk]"]`, the instance on the Marks card that the legend belongs to.
- `show-legend`: `false` hides, `true` shows. Not a toggle: repeating a call changes nothing.

## Preconditions
- The field is on the Marks card of that encoding (a color pill for a color legend).
- No dialog showing; the sheet need not be shown.

## Traps
- Tableau puts a hidden legend card back whenever its sheet is shown again (`goto-sheet`, an image export, any `run` or
  grouped command that shows the sheet): the hide lives only in the window's card list. The bridge remembers every
  successful `show-hide-legend` with `show-legend: false` and hides the legend again after each `goto-sheet` it sees
  (session memory; `show-legend: true`, renaming and deleting the sheet update it). `tableau-cli sheet cards
  '{"legends":false}' --sheet S` hides every legend card of a sheet in one call. Verified: hide, switch sheets
  three times, `read window` shows no color card, and the image has no legend.
- Read the result from the window, not the worksheet XML: `read window <sheet>` shows
  `<card pane-specification-id="0" param="[ds].[none:Rep:nk]" type="color"/>` in the right edge strip while the
  legend is shown; hiding removes the card, showing puts it back. The worksheet document has no card.
- `sheet legend` activates the target, waits for its render before running the command, checks the window card and restores
  the original tab. During the Application Test reopen, a hide after immediate activation failed this readback while both
  the hide and a repeated hide on the active `Slope Graph` succeeded. After cycling tabs, an SVG export still included
  the color legend and extra region labels even though `read window "Slope Graph"` had no color card. The grouped
  command's visibility result describes the window card. A saved workbook or an exported image needs its own check.
- Returns `{}` for success and for a field that has no legend; check the window.

## Example
    run tabdoc:show-hide-legend {"worksheet":"d6-a","legend-type":"color","legend-names":["[federated.1stationary0000000000000].[none:Rep:nk]"],"show-legend":false}
    read window d6-a

Verified live: hide removed the color card, show re-added it; no document import.
