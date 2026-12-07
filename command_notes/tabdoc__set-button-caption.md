# Dashboard buttons: tabdoc:set-button-caption and the other set-button-* commands

## Use
Properties of a Navigation or Download button object (add it with `tabdoc:add-dashboard-object`,
`object.navigation` / `object.export`): caption, tooltip, background color, border, caption font, click action,
type (text or image), image path. Family: `set-button-caption`, `-tooltip`, `-background-color`,
`-border-properties`, `-caption-font-bold|-italic|-underlined|-color|-name|-size`, `-click-action`, `-type`,
`-image-path`, `-behaviour`.

## Arguments that worked
- Every call takes `dashboard-object-handle` and `dashboard-object-current-state-handle`, both from
  `tabdoc:get-zone-common {dashboard, dashboard-device-layout: "default", zone-id}` (`dashboardObjectHandle`,
  `dashboardObjectCurrentStateHandle`). The result is `{dashboardObjectNewStateHandle}`: use it as the next call's
  current state (or read `get-zone-common` again).
- `set-button-caption {text}`, `set-button-tooltip {button-object-tooltip-text}`,
  `set-button-background-color {button-object-background-color: "#336699"}`,
  `set-button-caption-font-bold {is-font-bold}`, `-font-color {font-color}`, `-font-size {font-size}`,
  `set-button-border-properties {button-object-border-style: bs-solid, button-object-border-width, button-object-border-color}`,
  `set-button-type {dashboard-button-type: image|text}`, `set-button-image-path {button-object-image-path}`.
- Click action: `set-button-click-action {button-object-click-action: 'tabdoc:goto-sheet window-id="{<sheet id>}"'}`
  (the window id of a sheet is its id in `read sheets`); stored as `<button action="tabdoc:goto-sheet window-id=...">`.
  `get-button-object-pres-model {dashboard-object-state-handle}` reads the button back; the saved XML shows
  `<caption>`, `<tooltip-text>`, `<button-caption-font-style>`, `<format attr=...>`, `<image-path>`.
- State index: captions, tooltips and images of a two-state button take `active-visual-state-index` 0 or 1.

## Preconditions
- These commands name no sheet: run with `--show <dashboard>` (in the shared session `--show` counts as the sheet and
  must be yours).

## Traps
- `tabdoc:set-button-behaviour` (`toggle`) applies but reports error 6ECEB354, and after it every write in that
  session reports 6ECEB354 although it is applied (a modal error blocks `save`): restart the session. For a
  show/hide button use `tabdoc:add-visibility-toggle-button` instead.
- `tabdoc:get-button-config-dialog` also leaves the session in that state (and later `set-button-type` needs a batch
  id): do not call it. `set-button-type image` removes the caption and font of the button.
- An invalid click action string (`navigate`) fails with 3D60D8F3 and is still stored.
- `dashboard-object-dont-notify: true` fails with 6EA18A9E.

## Example
    run tabdoc:set-button-caption '{"dashboard-object-handle":"{...}","dashboard-object-current-state-handle":"{...}","text":"Go"}' --show Dash
