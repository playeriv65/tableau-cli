Prefer: tableau-cli action delete  (it builds the arguments for you; `tableau-cli action delete --help` shows its body)

# tabdoc:remove-actions

## Use
Remove a workbook action by its internal id. The grouped command commits the deletion and checks that the id is gone.

## Arguments that worked
`action delete` takes one `id` from the create result or `get-actions`. Raw `remove-actions` takes `action-ids`.

## Preconditions
- Use a private session and an existing action id.

## Traps
- The raw command stages the deletion. `commit-action-changes` commits it.

## Example
    tableau-cli action delete '{"id":"[Action1_c4d30ee29ad749dbb4d44da451d9acd8]"}'
