Prefer: tableau-cli datasource grid-menu  (it builds the arguments for you; `tableau-cli datasource grid-menu --help` shows its body)

# tabdoc:build-data-preview-area-context-menu

## Use
The column menu of the Data Source page's data grid (Pivot, Remove Pivot, Merge Mismatched Fields, Hide, Unhide,
Rename, Copy Values, Create Calculated Field...). Use `tableau-cli datasource grid-menu`: it builds
this menu, finds the item by its label and runs the item's own command, by the registry id the menu item carries,
because `connection-add-pivot` and `connection-remove-pivot` are not in the catalogue and `run` cannot send them.

## Arguments that worked
- Raw: `{"field-names":["[<ds>].[Dislike]","[<ds>].[Like]"],"datasource":"<ds>"}`. The field names must be qualified
  with the datasource; a bare `[Dislike]` answers error 8EAB519C "No such datasource". The menu lists the items for
  that selection, `isVisible` false for the ones that do not apply (Remove Pivot on unpivoted columns).
- Command, pivot the five Likert columns (selection of columns = the fields):
  `tableau-cli datasource grid-menu '{"fields":["[Dislike]","[Slightly Dislike]","[Neutral]","[Slightly Like]","[Like]"],"item":["Pivot"]}' --datasource <ds>`
  The result lists the grid's columns afterwards: `[Pivot Field Names]`, `[Pivot Field Values]`.
- Remove: `{"fields":["[Pivot Field Values]"],"item":["Remove Pivot"]}` gives the five original columns back.
- `{"fields":[...],"list":true}` lists the menu items.
- Read back the document: `run tabdoc:get-existing-datasource-connection-xml {"datasource":"<ds>"}` shows
  `<relation name='Pivot' type='pivot'>` with `<tag name='Pivot Field Names'>` and a `<group name='Pivot Field Values'>`
  of the columns; after Remove Pivot it is the plain `type='table'` relation again. The saved workbook holds the same.
- The menu's own command is `tabdoc:connection-add-pivot pivot-group-fields=[...]` (`connection-remove-pivot` the same).

## Preconditions
- The data source is connected (`tabui:data-catalog-connect-to-file`) and the data must be wide. The Data Source page
  does not need to be shown. Data source changes: use a private session.

## Traps
- The pivot columns are named by Tableau (`Pivot Field Names`, `Pivot Field Values`); a rename is the grid's Rename.
- The relation is named `Pivot`; a later extract needs `extract-current-selected-table` `Pivot`.

## Example
    run tabui:data-catalog-connect-to-file {"dsclass":"excel-direct","filepath":"D:/.../likert.xlsx"}
    read datasources
    tableau-cli datasource grid-menu {"fields":["[Dislike]","[Like]"],"item":["Pivot"]} --datasource <ds>
