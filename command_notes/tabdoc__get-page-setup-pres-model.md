# tabdoc:get-page-setup-pres-model

## Use
Read the print settings of a worksheet. Use `tableau-cli sheet page-setup` to set supported properties through
Tableau Desktop's native File > Page Setup dialog.

## Arguments that worked
Pass `sheet` with the worksheet name. The response's `pageSetup` contains the print settings.

## Preconditions
The worksheet must exist in the open workbook.

## Traps
`sheet page-setup` edits print visibility, repeated headers, pane breaks, centering, orientation and legend layout.
Print margins, scaling and page dimensions are available in the read model.

## Example

    run tabdoc:get-page-setup-pres-model '{"sheet":"Sales"}'
    sheet page-setup '{"pageOrientationOption":"landscape","centerHorizontally":true}' --sheet Sales
