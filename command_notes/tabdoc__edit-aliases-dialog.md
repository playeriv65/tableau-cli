Prefer: tableau-cli field aliases  (it builds the arguments for you; `tableau-cli field aliases --help` shows its body)

# tabdoc:edit-aliases-dialog

## Use
The Data pane menu's Aliases... (and a pill's Edit Aliases...): the Edit Aliases dialog, where each member of a
dimension gets a display alias. `run` alone only opens a dialog that the bridge then closes. Use `tableau-cli field aliases`,
which fills the dialog and accepts it.

## Arguments that worked
- `tableau-cli field aliases --datasource <name>`: `{"field": "[Region]", "aliases": {"East": "Eastern", "Africa": "AF"}}`.
  An empty alias (`""`) clears that member's alias. The result lists every member that has an alias.
- Underneath: `tabdoc:edit-aliases-dialog {fn, worksheet}` opens the modal Qt dialog (EditAliasesDialog, a table with
  the member in column 0 and the editable alias in column 2); the grouped command sets the cells through the table's model and
  clicks OK, and the dialog runs `tabdoc:commit-alias-changes {uid}` and `release-component` itself.

## Preconditions
- The workbook has a worksheet (the command takes one). Members must exist in the field's domain; a missing member
  fails before anything is committed.

## Traps
- The command blocks until the dialog closes, so no other command can run while it is open: do not drive it with
  `run` and `try-set-aliases`/`get-alias-pres-model` (they answer HTTP 500 or an internal error without the dialog's
  controller uid, and the uid only exists while the dialog is open).
- A member without an alias shows under its own name in the dialog.
- Aliases land in the datasource `<column><aliases><alias key="&quot;East&quot;" value="Eastern"/>`.

## Example
`tableau-cli field aliases {"field":"[Region]","aliases":{"East":"Eastern","Africa":"AF"}}` then `{"East":""}`: the column
holds two aliases, then only Africa's. Header-level alias edits (selected node) have no native
command (node selections are not invokable).
