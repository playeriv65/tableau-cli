Prefer: tableau-cli field hierarchy  (it builds the arguments for you; `tableau-cli field hierarchy --help` shows its body)

# tabdoc:add-drill-path (hierarchy)

## Use
Data pane field menu > Hierarchy > Create Hierarchy / Add to Hierarchy / Remove from Hierarchy. `tableau-cli field hierarchy`.

## Arguments that worked
`tableau-cli field hierarchy '{"name":"People","levels":["[Region]","[Rep]"]}' --datasource <...>` gives
`<drill-path name="People">` with both fields in order. `{"name":"People","rename":"Staff"}` renames
(`edit-schema-drill-path-name-without-validating`); `{"name":"Staff","levels":[]}` removes it.

## Preconditions
- These menu commands are unknown to invokeCommand; they run by the registry id read from the field's Data pane
  menu (`tableau_data_pane`).

## Traps
- A field belongs to one hierarchy: the grouped command takes every level out first, then adds them in order.
- Level order is the order of `levels`, top first.

## Example
    tableau-cli field hierarchy '{"name":"People","levels":["[Region]","[Rep]"]}' --datasource "Orders (Stationary Company Sales)"
