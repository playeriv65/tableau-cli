Prefer: tableau-cli field group  (it builds the arguments for you; `tableau-cli field group --help` shows its body)

# tabdoc:categorical-bin-edit (Edit Group)

## Use
Builds the Edit Group model of a group field; `categorical-bin-rename-bin`, `categorical-bin-move-items` and
`categorical-bin-remove-items-from-bin` act on it. `tableau-cli field group`.

## Arguments that worked
`tableau-cli field group '{"field":"[Region (group)]","rename":[{"from":"Central & East","to":"Inland"}],
"move":[{"members":["West"],"to":"Inland"}]}' --datasource <...>` gives `{"groups":{"Inland":3},"other":null}`.
`"to": null` takes members out of every group. Renames run first, then moves.

## Preconditions
- `field` is an existing group (`calculation class="categorical-bin"`), by name or caption. A group is made with
  `categorical-bin-add {fn}` then `categorical-bin-create-bin-with-items {fn, item-indices}`.

## Traps
- The rename and move commands need the model built by `categorical-bin-edit` first ("Unable to complete action"
  otherwise); item indices come from a model read through Frida, which the grouped command does.
- Each command writes the group at once; the Other group exists only while it has members.

## Example
    tableau-cli field group '{"field":"[Region (group)]","move":[{"members":["Central"],"to":null}]}' --datasource "Orders (Stationary Company Sales)"
