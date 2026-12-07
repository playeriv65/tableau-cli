# tabdoc:drop-on-schema-section (field folders: unsupported)

## Use
Drop fields on a Data pane section or folder (`folder-role` dimensions|measure|groups|parameters|common,
`field-folder-name`). Related: `edit-schema-field-folder-name-without-validating`,
`validate-and-edit-schema-field-folder-name`, `validate-schema-field-folder-name`.

## Arguments that worked
None that create a folder. Both calls answer success and the data source document has no `<folder>`:
- `edit-schema-field-folder-name-without-validating {datasource, folder-role: dimensions, field-folder-name: "", proposed-name: "Geo"}` returns `{"fn": "[].[folder].[dimensions].[Geo]"}`.
- `drop-on-schema-section {datasource, folder-role: dimensions, columns: ["[ds].[City]"], field-folder-name: "Geo"}` returns `{}`.

## Preconditions
The Data pane's "Group by Folder" mode (datasource `<layout show-structure>`); the field menu has no Folders item
while the pane groups by table.

## Traps
- The Group by command is not in the catalogue and no QAction carries it (793 actions listed,
  a command recording). The strings `add-to-folder`,
  `build-data-schema-field-folder-context-menu`, `set-data-preview-custom-field-order` exist in tabdoc.dll without a
  command description. The Data pane is an embedded web page, so by the user's ruling no UI path was tried.
- Result: folders are unsupported in the CLI.

## Example
See Arguments; saved XML after both calls: `<layout dim-ordering="alphabetic" measure-ordering="alphabetic" show-structure="true"/>`, no `<folder>`.
