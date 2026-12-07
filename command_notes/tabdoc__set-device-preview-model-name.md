# Device preview: tabdoc:set-is-device-preview-visible, set-device-preview-layout, set-device-preview-model-name, set-device-orientation

## Use
The Device Preview bar of the dashboard: show it, pick the layout (`default|desktop|tablet|phone`), the device model
and portrait or landscape. Read back with `get-is-device-preview-visible`, `get-device-preview-layout`,
`get-device-preview-model-name`, `get-device-preview-orientation`, `get-device-layout-info-list` (models and sizes).

## Arguments that worked
- All take `dashboard`. `set-is-device-preview-visible {is-visible, use-tablet-as-default-preview}`,
  `set-device-preview-layout {dashboard-device-layout}`,
  `set-device-preview-model-name {device-name: "iPhone 14", dashboard-device-layout, use-tablet-as-default-preview}`,
  `set-device-orientation {dashboard-device-layout, is-portrait, use-tablet-as-default-preview}`.
- Verified live: visible false -> true, layout default -> phone, model "iPhone 14", orientation portrait ->
  landscape, each read back with its `get-*`. `get-device-layout-info-list` gives the valid model names per layout.

## Preconditions
- `--show <dashboard>`.

## Traps
- No attribute appears in the dashboard XML (`<devicelayouts>` is unchanged): this is preview state, read it back
  with the `get-*` commands.

## Example
    run tabdoc:set-device-preview-model-name '{"dashboard":"Dash","device-name":"iPhone 14","dashboard-device-layout":"phone","use-tablet-as-default-preview":false}' --show Dash
