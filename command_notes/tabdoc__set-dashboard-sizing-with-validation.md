Prefer: tableau-cli dashboard size  (it builds the arguments for you; `tableau-cli dashboard size --help` shows its body)

# tabdoc:set-dashboard-sizing-with-validation, set-dashboard-sizing

## Use
Dashboard > Size and Story > Size: fixed, range, automatic. Saved as the board's `<size>` element.

## Arguments that worked
- Dashboard, one call: `tabdoc:set-dashboard-sizing-with-validation {dashboard, dashboard-sizing-mode: fixed|range|automatic,
  min-width, min-height, max-width, max-height, dashboard-sizing-dimension}`.
  - fixed: min = max = size, dimension `fixedwidth` -> `sizing-mode="fixed" minwidth=maxwidth=1200 ...`.
  - range: dimension `mins` (or `maxs`) with all four numbers -> `sizing-mode="range"`.
  - automatic: all zeros, dimension `no` -> `<size sizing-mode="automatic"/>`.
- Story: `tabdoc:set-dashboard-sizing {dashboard: <story>, min-width, min-height, max-width, max-height}` (min = max) wrote
  `<size minwidth=maxwidth=1100 minheight=maxheight=700>` on the story. `get-size-option-for-storyboard`,
  `get-all-storyboard-size-options` list "Fit to story" sizes.
- Read: `tabdoc:get-dashboard-sizing {dashboard}` (current mode and numbers).

## Preconditions
- The dashboard or story exists.

## Traps
- `set-dashboard-sizing` on a dashboard does not validate: with min != max it raised an internal error dialog (6A063CF5)
  and still left `sizing-mode="fixed"` with different min and max. Use the `-with-validation` command for dashboards.
- Range with dimension `minwidth` from a fixed 1200x700 state raised the same dialog; `mins` / `maxs` worked.
- Device layouts: `dashboard-device-layout` (default|desktop|tablet|phone), not tried.

## Example
    run tabdoc:set-dashboard-sizing-with-validation '{"dashboard":"d7-dash","dashboard-sizing-mode":"fixed","min-width":1200,"min-height":700,"max-width":1200,"max-height":700,"dashboard-sizing-dimension":"fixedwidth"}'
