# tabdoc:change-halo

## Use
Marks card > Color > Effects > Halo. No catalogue entry: runs by registry id. Same shape as `change-border` (same picker
popup class, control `__mark_mark-halo`).

## Arguments that worked
`{"is-auto": false, "is-none": false, "color": "rgb(255,0,0)"}`: stored `has-halo` true and `halo-color` `#ff0000` in the
pane's mark style rule. `is-none` and `is-auto` as for `change-border` (not run).

## Preconditions
The worksheet is shown; the active Marks card layer.

## Traps
- The popup control was disabled for every mark type tried (line, circle, bar, area, text, shape, square, polygon; map
  types not tried), so the command was recorded with the control force-enabled. It writes `has-halo` and `halo-color`,
  but the render was not checked and Tableau may not draw a halo for these mark types.

## Example
    run --show "Sheet 1" tabdoc:change-halo {"is-auto":false,"is-none":false,"color":"rgb(255,0,0)"}
