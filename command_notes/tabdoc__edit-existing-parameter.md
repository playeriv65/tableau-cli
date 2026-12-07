Prefer: tableau-cli parameter edit  (it builds the arguments for you; `tableau-cli parameter edit --help` shows its body)

# tabdoc:edit-existing-parameter

## Use
Opens the Edit Parameter dialog's controller on a parameter; the dialog's `parameter-edit-*` commands then change
it and `commit-parameter-edits` saves. `tableau-cli parameter edit`.

## Arguments that worked
Body `{"parameter":"[Parameter 1]","caption":"Top N","dataType":"integer","domain":{"type":"range","min":"1",
"max":"20","step":"1"},"value":"5","format":"0"}`; a list domain is `{"type":"list","members":[{"value":"a",
"alias":"Apple"}]}`, then `valueIndex` picks the current value. `null` clears a range bound, `valueField` or
`comment`.

## Preconditions
- The parameter exists. To create one, use `tableau-cli parameter create`.

## Traps
- The dialog is a web view; the bridge keeps its controller, commits, then lets the dialog close itself. A
  `dialog-not-shown` warning only says the dialog did not appear; the edits are committed.
- Domain `members` apply to a list, `min`, `max`, `step` and `period` to a range.

## Example
    tableau-cli parameter edit '{"parameter":"[Parameter 1]","domain":{"type":"list","members":[{"value":"1"},{"value":"2"}]},"valueIndex":0}'
