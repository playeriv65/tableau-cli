Prefer: tableau-cli mark palette  (it builds the arguments for you; `tableau-cli mark palette --help` shows its body)

# tabdoc:assign-categorical-color-palette

## Use
Edit Colors > Select Palette > Assign Palette for a discrete field on Color. The grouped command
`categorical-palette` runs all steps below.

## Arguments that worked
1. `tabdoc:get-categorical-color-encoding {"worksheet": S, "field-vector": ["[ds].[none:Rep:nk]"]}` allocates the
   dialog's component and returns `categoricalColorEncoding.componentId` (2 in the session) and `colorPalettes`
   with every offered `colorPaletteId` (`tableau10_10_0`, `tableau20_10_0`, `color_blind_10_0`,
   `seattle_grays_10_0`, `traffic_light_10_0`, ...; `""` is Automatic).
2. `tabdoc:assign-categorical-color-palette {"worksheet": S, "component-id": 2, "color-palette-id":
   "color_blind_10_0", "apply-colors": true}` (`reverse-palette-order` optional). Returns `{}`.
3. `tabdoc:release-component {"component-id": 2}`.

## Preconditions
- The field is on Color on the worksheet (discrete). The component id is valid only after step 1: guessed ids fail
  with "Unable to complete action".

## Traps
- The worksheet XML does not show the palette. The saved workbook holds it in the datasource styles:
  `<encoding attr='color' field='[none:Rep:nk]' palette='color_blind_10_0' type='palette'>`.
- `apply-colors` true is what recolors the marks and legend.

## Example
    tableau-cli mark palette {"field": "[ds].[none:Rep:nk]", "palette": "color_blind_10_0"} --sheet "Sheet 2"

Verified live: render (Color Blind palette) and saved .twb (`palette='color_blind_10_0'`); no document
import in the bridge log.
