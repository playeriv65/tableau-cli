# tabdoc:show-header

## Use
The pill context menu's "Show Header" check item for a discrete pill on Rows or Columns (checklist item 46,
A7 59). A toggle: it flips the pill's header display. Not in the command catalogue and not known to
`invokeCommand` ("Unknown command"): Tableau registers it with the pill menu and gives the menu item an id.

## Arguments that worked
- `shelf-item-id`: the pill's id from `get-shelves` (a number; the menu prints it as text, pass the number).
- Run it by the id of the menu item, not by name: build the pill menu while the bridge captures the ids
  (`tabdoc:build-shelf-item-context-menu`, see its note), then run `tabdoc:show-header` with that id through the
  carrier swap. The grouped command does all of it: `POST /v0/bridge/worksheets/{id}:pillMenu`
  `{"shelf": "columns", "field": "[ds].[none:Rep:nk]", "item": "Show Header", "checked": false}`.
  `checked` is the state the item must end in; an item already in that state runs nothing.
- Same XML as the raw style command: `<style-rule element="label"><format attr="display" field=... value="false"/>`.

## Preconditions
- The worksheet must be shown (the grouped command shows it and restores the active sheet): `get-shelves` and the pill menu
  work on the shown sheet.
- The pill is discrete. For an axis (continuous pill) use `set-sheet-style-bool` on `elementAxis`.

## Traps
- It toggles. Calling it twice returns to the start, so read the menu's `isChecked` first (absent = unchecked).
- Tableau omits `isChecked` from an unchecked item; the grouped command treats absent as false.
- The menu item id changes with the menu build; do not cache it.
- Easier equivalent without the menu: `set-sheet-style-bool` with `elementLabel` + `saDisplayHeader` (see
  tabdoc__set-sheet-style-bool.md); verified to write the same XML.

## Example
`pillMenu` with `{"shelf": "columns", "field": "[federated.1stationary0000000000000].[none:Rep:nk]",
"item": "Show Header", "checked": false}` then `checked: true` to restore. Verified live: `value="false"`
then `value="true"` in the XML, the Rep headers disappear from the render; the same call again runs nothing.
