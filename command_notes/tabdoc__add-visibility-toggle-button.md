# tabdoc:add-visibility-toggle-button

## Use
Floating show/hide button for chosen dashboard zones (Dashboard pane: Show/Hide Button of a zone's menu).

## Arguments that worked
- `dashboard`, `zone-ids` (list): returns `{"zoneId": N}`; the zone is a `dashboard-object` button with
  `<toggle-action>tabdoc:toggle-button-click-action window-id=... zone-id=N zone-ids=[...]</toggle-action>` and two
  visual states. Run with `--show <dashboard>`.

## Preconditions
- An existing dashboard with the zones to toggle.

## Traps
- Its captions and images are set with the `set-button-*` commands (see `tabdoc__set-button-caption.md`).

## Example
    run tabdoc:add-visibility-toggle-button '{"dashboard":"Dash","zone-ids":[4]}' --show Dash
