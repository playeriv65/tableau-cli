# tabdoc:set-number-format-sheet-style

## Use
Number format of a pill on the worksheet (Format pane > Numbers for a field in Pane, Axis or Header). Writes `text-format` for the field in the style rule of the element.
Replaces `format-worksheets` numberFormats.

## Arguments that worked
- `sheet`, `style-attribute`: `saTextFormat`.
- `style-contexts`: `[{"element-instance-id":"","field-vector":["[ds].[sum:Total:qk]"],"style-element":"elementCell","style-scope":"fsNone","style-class":"dcNormal"}]`.
  `elementCell` = mark values (a measure on Text or Label), `elementAxis` = axis tick labels, `elementLabel` =
  header pill. One call per element.
- `number-formatting-options`, as in `tabdoc:set-default-number-format`:
  `{"formatCode":"custom-percentage","decimalPlaces":0,"lcid":1033}` gives `p0%`;
  `{"formatCode":"custom-currency","decimalPlaces":0,"displayFormatPrefix":"$","showSeparator":true,"lcid":1033}`
  gives `c!en_US!"$"#,##0`.
- The field-vector takes the exact instance, also a table calc instance such as `[pcto:sum:Total:qk:2]`.

## Preconditions
- The pill is used on the worksheet.

## Traps
- A dual or synchronized axis (two measures on Rows, `Dual Axis`) ignores this style for its tick labels: the
  `text-format` is written for the axis field (`elementAxis`, scope fsNone or fsRows, applied twice) and the render
  still shows plain numbers (checked live 2026-11-18, avg and min of Total on Rows). What works is the field's
  default number format: `tableau-cli field set '{"field":"[Total]","numberFormat":{"type":"currency","decimals":0,
  "prefix":"$"}}' --datasource <ds>`; both axes then read $1,050 ... $0 (render checked). It formats the field
  everywhere (axes, labels, tooltips), which is what a whole-chart currency axis needs.
- Changing the format code keeps 2 decimals the first time (currency gave `#,##0.00`); send the same call again and
  the decimals apply. Percentage with 0 decimals applied on the first call.
- Currency needs `displayFormatPrefix`, else no symbol.
- Date axis formats: `tabdoc:set-date-time-format-sheet-style`.
- Clear: `tableau-cli sheet style` with a context of the same element and field, attribute `saTextFormat`, type
  `string`, value null.

## Example
    run tabdoc:set-number-format-sheet-style {"sheet":"d6-a","style-attribute":"saTextFormat","style-contexts":[{"element-instance-id":"","field-vector":["[federated.1stationary0000000000000].[sum:Total:qk]"],"style-element":"elementCell","style-scope":"fsNone","style-class":"dcNormal"}],"number-formatting-options":{"formatCode":"custom-percentage","decimalPlaces":0,"lcid":1033}}

Verified live: `<style-rule element="cell"><format attr="text-format" field=... value="p0%"/>`
(elementAxis and elementLabel wrote their own rules the same way).
