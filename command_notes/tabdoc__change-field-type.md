Prefer: tableau-cli pill change  (it builds the arguments for you; `tableau-cli pill change --help` shows its body)

# tabdoc:change-field-type

## Use
Right-click menu Discrete / Continuous on a pill, in place.

## Arguments that worked
`{"field-type": "quantitative", "shelf-selection-model": {"shelfType": "columns-shelf", "shelfPosIndices": [0]}}`;
`ordinal` is Discrete. Live: `[qr:Order Date:ok]` -> `[qr:Order Date:qk]`. Registry id 2176cfb61cb311.

## Preconditions
The worksheet is shown; the pill index as in change-aggregation.

## Traps
Not registered for invokeCommand; it runs by registry id. Change the aggregation first when both change: the
role suffix (`ok` discrete, `qk` continuous) follows the field type.

## Example
    tableau-cli pill change '{"field":"[ds].[qr:Order Date:ok]","shelf":"columns","fieldType":"quantitative"}'
