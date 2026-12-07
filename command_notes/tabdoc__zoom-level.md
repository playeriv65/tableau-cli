Prefer: tableau-cli sheet fit  (it builds the arguments for you; `tableau-cli sheet fit --help` shows its body)

# tabdoc:zoom-level

## Use
The toolbar's Fit dropdown (View > Fit: Standard, Fit Width, Fit Height, Entire View; the combo box is
`ToolbarZoomComboBox`). The value is a percent for Standard and a negative code for the fits. Recorded by setting the combo
box's index through Frida with the recorder attached (CIS View > Fit).

## Arguments that worked
`{"worksheet": "<sheet>", "zoom-level": -2}` with the sheet shown (`run --show <sheet>`); the window XML (`read window`)
then has `<viewpoint><zoom type="..."/>`:
- `-2` Fit Width: `<zoom type="fit-width"/>`
- `-3` Fit Height: `<zoom type="fit-height"/>`
- `-1` Entire View: `<zoom type="entire-view"/>`
- `100` Standard: the `<zoom>` element is removed.

## Preconditions
The worksheet is shown. `worksheet` (or `visual-id-pres-model`) is required by the catalogue; the toolbar sends only
`zoom-level`.

## Traps
- Positive values other than 100 (D6 tried 1.0 and 1.5) are percents and show no `<zoom>`. 0 fails with "Error in parameters".

## Example
    run --show "Sheet 1" tabdoc:zoom-level {"worksheet":"Sheet 1","zoom-level":-2}
