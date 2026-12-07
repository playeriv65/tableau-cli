Prefer: tableau-cli sheet updates

# tabdoc:auto-update

## Use
Toggle **Auto Update Worksheet**. The grouped command reads the action's
checked state and triggers the matching Qt menu action only when the pause
state differs.

## Arguments that worked
`{"update-scope":"worksheet"}`, passed by the native menu action. Use the
grouped command so Tableau updates the checked UI state.

## Preconditions
Use a private session started with `--language en_US`. Activate the target
worksheet with `sheet activate` before requesting a change.

## Traps
An ordinary toggle will undo its own effect if repeated. Use the grouped
command to request a specific state. A refresh does not change the pause state.

## Example

    tableau-cli sheet updates '{"action":"pause"}' --sheet "Sales by Region"
    tableau-cli sheet updates '{"action":"resume"}' --sheet "Sales by Region"
