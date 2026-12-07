Prefer: tableau-cli field menu  (it builds the arguments for you; `tableau-cli field menu --help` shows its body)

# tabdoc:change-semantic-role

## Use
The Data pane field menu's Geographic Role (and Image Role) radio items: sets or clears a field's geographic role
(checklist item 79, Country/Region). Not in the command catalogue and unknown to `invokeCommand`: Tableau registers
it with the Data pane menu and gives each menu item an id. Run it through `tableau-cli field menu`.

## Arguments that worked
- `tableau-cli field menu --datasource <name>`: `{"field": "[Country]", "item": ["Geographic Role", "Country/Region"]}`.
  `item` is the menu labels from the top (case-insensitive). `["Geographic Role", "None"]` clears the role.
  `{"field": "[Country]", "list": true}` lists every item of the field's menu.
- The grouped command builds the menu (`tabdoc:build-data-schema-field-context-menu`), takes the id of the item, runs the
  item's own parameters (`data-column-name="[Country].[Name]"`, `field-vector`) by that id, then rebuilds the menu and
  reads the radio group back: `{"menu": "Geographic Role", "selected": ["Country/Region"]}`. That is the readback to
  trust (the old XML tool read `semantic-role` back and called a correct result an error).

## Preconditions
- A dimension of the data source (a measure's menu offers the same roles). Latitude and Longitude are disabled for a
  string field. Runs in a shared session as a data-source change: use a private session if it is refused.

## Traps
- The role written by the menu is `semantic-role="[Country].[Name]"` on the datasource `<column>`; the reference workbook
  holds `[Country].[ISO3166_2]` for the same menu choice on its data. Compare the saved column, not the menu label.
- Other items of the same menu run the same way (`Image Role > URL`, `Change Data Type`, `Hide`, ...), by label.
- An unknown label fails with the list of the menu's labels.

## Example
`tableau-cli field menu {"field":"[State]","item":["Geographic Role","State/Province"]}` then `["Geographic Role","None"]`:
the datasource column shows `semantic-role="[State].[Name]"` then `semantic-role=""`.
