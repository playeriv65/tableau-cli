# tabdoc:set-zone-style, tabdoc:set-zone-styles

## Use
Format > Dashboard zone styling in one call: rounded corners (`cornerRadius`, `cornerRadiusTopLeft`, ...), border,
fill, padding, margin. `set-zone-styles` does the same for several zones (`zone-ids-and-zone-styles`: list of
`{zoneId, styledBox}`). Reads back with `tabdoc:get-zone-style`.

## Arguments that worked
- `dashboard`, `zone-id`, `styled-box` `{"cornerRadius": 12}`: zone `<zone-style>` gets
  `<format attr="corner-radius" value="12"/>`. Per corner: `cornerRadiusTopLeft` etc. give
  `corner-radius-top-left`. `set-zone-styles` with two zones: verified (20/20 corners on a sheet, 8 on another).
- Other `styledBox` keys (jsonName): `borderStyle` (`bs-solid`...), `borderColor`, `uw` (border width), `padding*`,
  `margin*`, `fillColor` + `hasFill`.

## Preconditions
- `--show <dashboard>`. Rounded corners need the item to have a border or fill to be visible.

## Traps
- The call replaces the zone's whole style: fields you leave out reset (border color became `#000000`, margin and
  padding dropped). To change one field, read `get-zone-style`, edit the box and send all of it. For single
  border/background/padding fields use `set-zone-style-*` (see `tabdoc__set-zone-style-border-color.md`).
- 1 undo step.

## Example
    run tabdoc:set-zone-style '{"dashboard":"Dash","zone-id":3,"styled-box":{"cornerRadius":12}}' --show Dash
