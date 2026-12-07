# tabdoc:add-dashboard-object

## Use
The Dashboard pane's own object drop: adds any object of the Objects list to a dashboard, including the ones
`add-object-to-dashboard` cannot make (Image, Navigation and Download buttons). Web Page (`object.web`) is not covered:
by the user's decision no embedded web page work is done here. Returns `{}`; read the new
zone id from `read xml <dashboard>`.

## Arguments that worked
- `dashboard`, `add-as-floating` (true = floating, false = tiled), `dashboard-object-identifer` (sic, Tableau's
  spelling), one of the ids `tabdoc:get-all-object-pane-items` lists:
  `object.horizontal`, `object.vertical` (containers), `object.text`, `object.blank`, `object.image` (zone
  `type-v2="bitmap"`), `object.navigation` and `object.export` (Download button; both
  `type-v2="dashboard-object"` with a `<button>`; the Download button comes with an `export-button-action` for pdf),
  `object.extension`, `com.tableau.pulse-metric`, `com.tableau.extensions.actionEngine`.
- `drop-location` ({x, y}) is optional; without it a floating object lands at the default position and each new one is
  offset.

## Preconditions
- Run with `--show <dashboard>`. An existing dashboard name.

## Traps
- `add-object-to-dashboard` with `zone-type` bitmap / dashboard-object fails (7981D9E0 / EF4D6E95); this command is the
  one that works. Web Page: not done (not tried further, no web page URL editing).
- The object has no properties yet: Image by
  `tabdoc:update-image-object-properties`, buttons by the `set-button-*` commands (see
  `tabdoc__set-button-caption.md`).
- 1 undo step.

## Example
    run tabdoc:add-dashboard-object '{"dashboard":"Dashboard 1","dashboard-object-identifer":"object.image","add-as-floating":true}' --show "Dashboard 1"
