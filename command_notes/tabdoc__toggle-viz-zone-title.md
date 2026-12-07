# tabdoc:toggle-viz-zone-title

## Use
Show Title / Hide Title of a sheet zone on a dashboard. A toggle: a hidden title is `show-title="false"` on the zone.

## Arguments that worked
- `dashboard`, `zone-id` (the sheet's zone, not the sheet name). `zone-ids` for several.

## Preconditions
- The zone id of the worksheet zone (from add-sheet-to-dashboard or `read xml`).

## Traps
- It flips the state; read the zone's `show-title` back. 1 undo step.

## Example
    run tabdoc:toggle-viz-zone-title '{"dashboard":"Dashboard 1","zone-id":7}'
