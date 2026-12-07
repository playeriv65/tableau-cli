Prefer: tableau-cli pill menu for Rows, Columns and Marks cards, or tableau-cli filter context for a Filters shelf pill

# tabdoc:build-shelf-item-context-menu

## Use
Lists the context menu of a pill on a shelf, with each item's label, check state and the exact command (with
parameters) the UI runs. This is how to find the command behind a pill menu item (Show Header, Include in Tooltip,
Dimension/Attribute/Measure aggregation, Sort..., Remove) without driving the UI. Read-only.

## Arguments that worked
- `shelf-item-id`: the pill's `shelfItemId` from `get-shelves {visual-id: {worksheet, dashboard: ""}}`.
- `shelf-type`: `columns-shelf` or `rows-shelf`; `pane-spec`: `0`.

## Preconditions
- The worksheet is the shown one (get-shelves lists the shown sheet).

## Traps
- The result is `{commands: {commandItems: [...]}}`; items have `commandsType` item | separator | subcommands.
  An unchecked item has no `isChecked`.
- The `command` text is `tabdoc:name key="1" key={json} key=["a"]`: quoted numbers are numbers in the real command.
- Commands that `invokeCommand` rejects as unknown (show-header) are only runnable by the menu item id; the bridge
  captures ids while this command builds the menu (`tableau-cli pill menu`).

## Example
Pill menu of a discrete dimension on Columns lists: Filter..., Show Filter, Show Highlighter, Sort...,
Show Header (`tabdoc:show-header shelf-item-id="1"`), Include in Tooltip, Edit Aliases..., Find in Data pane,
Dimension, Attribute, Measure > Minimum/Maximum/Count/Count (Distinct) (`tabdoc:change-aggregation aggregation=...
shelf-selection-model={...}`), Edit in Shelf, Remove. The Measure items are the in-place aggregation change
(checklist items 33, 37).

Dual Axis (batch d5): the second measure pill menu lists `Dual Axis` (`tabdoc:dual-axis`, unregistered): `tableau-cli pill menu {"shelf":"rows","field":"[ds].[min:Total:qk]","item":"Dual Axis"}`. See tabdoc__toggle-dual-axis.md.
