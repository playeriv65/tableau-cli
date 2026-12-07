Prefer: tableau-cli mark border  (it builds the arguments for you; `tableau-cli mark border --help` shows its body)

# tabdoc:change-border

## Use
Marks card > Color > Effects > Border (CIS 63, white mark borders). No catalogue entry: runs by registry id. Found by
calling the picker popup's `UberColorPickerWidget::HandleColorSwatchClicked` through Frida (the popup is a
`UberColorPickerCtrlDark` combo box; its swatch click commits).

## Arguments that worked
- Color: `{"is-auto": false, "is-none": false, "color": "rgb(255,255,255)"}`; stored `has-stroke` true and
  `stroke-color` `#ffffff` in the pane's mark style rule.
- None: `{"is-auto": false, "is-none": true, "color": "rgb(255,255,255)"}` stores `has-stroke` false.
- Automatic: `{"is-auto": true, "is-none": false, "color": "rgb(255,255,255)"}` stores `has-stroke` true and drops
  `stroke-color`.
The popup sends all three keys; `color` is `rgb(r,g,b)`.

## Preconditions
The worksheet is shown (`run --show <sheet>`); acts on the active Marks card layer. The popup disables Border for
Line, Text and Shape marks; circle, square, bar, area and polygon accept it. Render checked on circles: white outlines.

## Traps
- The command itself does not check the mark type, so it also writes for a mark type whose popup control is disabled.

## Example
    run --show "Sheet 1" tabdoc:change-border {"is-auto":false,"is-none":false,"color":"rgb(255,255,255)"}
