Prefer: tableau-cli field set  (it builds the arguments for you; `tableau-cli field set --help` shows its body)

# tabdoc:set-default-date-time-format

## Use
Data pane > date field > Default Properties > Date Format. Writes `default-format` on the column.
Command: `tableau-cli field set '{"field":"[OrderDate]","dateFormat":"mmm yyyy"}' --datasource <name or caption>`.

## Arguments that worked
`{"value-string": "mmm yyyy", "field-vector": ["[ds].[OrderDate]"]}`; the value is Tableau's custom date code.
Live: `default-format="mmm yyyy"`. An empty string is the automatic format.

## Preconditions
- A date or datetime field.

## Traps
- `field-vector` takes `[datasource internal name].[Field]`, not the caption. The grouped command builds it.

## Example
    tableau-cli field set '{"field":"[OrderDate]","dateFormat":"mmm yyyy"}' --datasource "Orders (Stationary Company Sales)"
