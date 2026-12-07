Prefer: tableau-cli field set  (it builds the arguments for you; `tableau-cli field set --help` shows its body)

# tabdoc:validate-and-edit-schema-field-caption

## Use
Data pane > field > Rename. Command: `tableau-cli field set '{"field":"[Rep]","caption":"Salesperson"}' --datasource <...>`.
`"caption": null` runs `reset-field-caption` (the column loses its caption).

## Arguments that worked
`{"unique-name":"[ds].[Rep]","caption":"Salesperson"}` gives `<column caption="Salesperson" name="[Rep]">`;
headers render "Salesperson" (checklist item 16).

## Preconditions
- `unique-name` is `[datasource internal name].[Field]`.

## Traps
- A caption another field already has is refused by the validation; the grouped command fails with Tableau's message.

## Example
    tableau-cli field set '{"field":"[Rep]","caption":"Salesperson"}' --datasource "Orders (Stationary Company Sales)"
