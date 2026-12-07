Prefer: tableau-cli field add  (it builds the arguments for you; `tableau-cli field add --help` shows its body)

# tabdoc:get-drop-field-aggregations

## Use
The field instances a right-drag Drop Field dialog offers for a field on a shelf: aggregations (SUM, AVG,
MEDIAN, ...) of a measure, date levels of a date. Read-only. Run it before a drop to learn the exact instance
names (`[<ds>].[sum:Sales:qk]`).

## Arguments that worked
- `fn`: `[<datasource>].[<Column>]` (the column, not an instance)
- `shelf-type`: `rows-shelf`, `columns-shelf` or `encoding-shelf`

## Preconditions
- None; works on any sheet.

## Traps
- The result is `filterSelectMeasure.fieldDisplayList[].fn`. A field with no instances (Measure Names,
  generated Latitude/Longitude) has no `filterSelectMeasure`: drop it as it is.
- The datasource part is the internal name (`federated.0oqczq41ej6228137zhmj0hz7vo4`), not the caption.

## Example

    run tabdoc:get-drop-field-aggregations '{"fn":"[<ds>].[Sales]","shelf-type":"rows-shelf"}'
