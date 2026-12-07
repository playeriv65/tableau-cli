Prefer: tableau-cli field set  (it builds the arguments for you; `tableau-cli field set --help` shows its body)

# tabdoc:convert-to-discrete (field properties)

## Use
Data pane field menu items run by registry id: `convert-to-dimension`, `convert-to-measure`, `convert-to-discrete`,
`convert-to-continuous`, `set-default-aggregation`, `hide-field`, `unhide-field`; `change-data-type-menu-item` is
catalogued. `tableau-cli field set` with `role`, `type`, `defaultAggregation`, `hidden`, `dataType`.

## Arguments that worked
`{"field":"[Units]","defaultAggregation":"average"}` gives `aggregation="Avg"`; `{"role":"dimension",
"type":"discrete"}` and back; `{"field":"[Unit Cost]","hidden":true}` gives `hidden="true"`. Aggregations: sum
average median count count-d min max std-dev std-dev-p var var-p.

## Preconditions
- The field's menu offers a conversion only away from its current state; the grouped command skips one already in place.

## Traps
- A number format sent to a hidden field changed nothing (live): unhide first.
- Keys run in this order: caption, dataType, role, type, defaultAggregation, hidden, numberFormat, dateFormat,
  defaultSort.

## Example
    tableau-cli field set '{"field":"[Units]","defaultAggregation":"average"}' --datasource "Orders (Stationary Company Sales)"
