Prefer: tableau-cli dashboard add-object  (it builds the arguments for you; `tableau-cli dashboard add-object --help` shows its body)

# tabdoc:add-object-to-dashboard

## Use
Dashboard pane object drop: adds a text box, a blank, or a tiled container to a dashboard. Returns `{"zoneId": N}`.
Worked for zone-type `text`, `empty` (Blank), `layout-flow` (container; `is-horizontal` picks Horizontal or Vertical).

## Arguments that worked
- `dashboard`: dashboard name; `zone-type`: `text` | `empty` | `layout-flow`; `is-horizontal`: bool;
  `add-as-floating`: true = Floating (default rect about 10000x3750 for text and 33300x33250 for blank, in 1/100000
  of the dashboard, each new floating item offset by 1000 / 1250), false = Tiled.
- Tiled objects land where Tableau drops them by default (a vertical container became the target of the next tiled
  text; a following blank landed outside it). Move an item afterwards with `tabdoc:move-zone-within-layout-tree`
  (`new-parent-zone-id`).
- Text content afterwards: `tabdoc:set-zone-rich-text`. Position: `tabdoc:move-and-resize-zones`.

## Preconditions
- An existing dashboard name. The dashboard need not be shown.

## Traps
- zone-type `web`, `bitmap` and `dashboard-object` (Image, Button) fail with error 7981D9E0 or EF4D6E95: use
  `tabdoc:add-dashboard-object` (`object.image`, `object.navigation`, ...) instead. Web Page is not done.
- `paramctrl` with a `zone-param` of a parameter that does not exist still creates a dangling card.
- 1 undo step.

## Example
    run tabdoc:add-object-to-dashboard '{"dashboard":"Dashboard 1","zone-type":"text","is-horizontal":false,"add-as-floating":true}'
