Prefer: tableau-cli sheet updates

# tabdoc:run-update

## Use
Run the pending queries for the worksheet, equivalent to **Update Worksheet**.

## Arguments that worked
`{"update-scope":"worksheet"}`, passed by the native menu action.

## Preconditions
Use a private session started with `--language en_US` and activate the target
worksheet with `sheet activate`.

## Traps
Running an update leaves automatic updates paused if they were paused before.
This command acts on the worksheet's queries. Refreshing the datasource or
extract is a separate operation.

## Example

    tableau-cli sheet updates '{"action":"refresh"}' --sheet "Sales by Region"
