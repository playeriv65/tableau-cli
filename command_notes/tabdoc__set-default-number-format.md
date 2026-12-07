Prefer: tableau-cli field set  (it builds the arguments for you; `tableau-cli field set --help` shows its body)

# tabdoc:set-default-number-format

## Use
Data pane > field > Default Properties > Number Format. Writes `default-format` on the field's column.
Command: `tableau-cli field set '{"field":"[Total]","numberFormat":{...}}' --datasource <name or caption>`.

## Arguments that worked
`number-formatting-options` is the dialog's pres model (jsonName keys): `formatCode` (auto-format, custom-number,
custom-currency, custom-percentage, custom-scientific, custom, system-number, system-currency), `lcid`,
`decimalMark`, `separatorCharacters`, `decimalPlaces`, `showSeparator`, `formatString` (custom only), `unitsFormat`,
`displayFormatPrefix`, `displayFormatSuffix`, `negativeFormat`; plus `field-vector: ["[ds].[Total]"]`.
Live results (en_US): currency + decimals 0 + prefix `$` -> `c!en_US!"$"#,##0`; percentage decimals 1 -> `p0.0%`;
number decimals 0 -> `n#,##0`; automatic removes `default-format`.

## Preconditions
- The field is a measure of a datasource (not the Parameters datasource) and is not hidden.

## Traps
- The command takes the prefix as typed. A currency without `displayFormatPrefix` renders bare numbers (the dialog's
  page fills in the locale symbol). The grouped command fills it from the workbook locale (`$` for en_US) and refuses a locale
  it does not know; `prefix: ""` gives no symbol.
- Changing the format code (number or currency from another code) keeps decimals at 2 whatever `decimalPlaces` says;
  the same command again, on a field already in that code, applies them. The grouped command sends the command twice (2 undo
  steps). Run directly, send it twice.

## Example
    tableau-cli field set '{"field":"[Total]","numberFormat":{"type":"currency","decimals":0}}' --datasource "Orders (Stationary Company Sales)"
