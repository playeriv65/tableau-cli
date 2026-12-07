# tabdoc:change-alpha-level

## Use
Marks card > Color > Opacity (mark opacity). No catalogue entry: runs by registry id. Found by calling
`QSpinBox::setValue` on the popup's `TableauSpinBox` through Frida with the recorder attached: the spin box's
`valueChanged` signal is what commits. Typing into the text box (`execute-ui-text-box-action set-text`), key clicks
and `increment` fire nothing, which is why batch D3 saw no command.

## Arguments that worked
`{"alpha-level": 128}`: 0..255 (50 percent is 128 or 129; the popup sends percent * 2.55). Stored as
`<format attr="mark-transparency" value="128"/>` in the pane's mark style rule (it is the alpha, not a percent).
`set-sheet-style-int saMarkTransparency` writes only the table style and does not render; use this command.

## Preconditions
The worksheet is shown (`run --show <sheet>`); acts on the active Marks card layer.

## Traps
- 255 is opaque. Render checked: 128 gives visibly translucent marks.

## Example
    run --show "Sheet 1" tabdoc:change-alpha-level {"alpha-level":128}
