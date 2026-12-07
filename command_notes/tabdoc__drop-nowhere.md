Prefer: tableau-cli field remove or tableau-cli filter remove  (it builds the arguments for you; `tableau-cli field remove --help` shows its body)

# tabdoc:drop-nowhere

## Use
A pill dragged off its shelf and dropped nowhere: removes the pill from Rows, Columns or a Marks card.
No catalogue entry: `run` sends it by registry id. Prefer `tableau-cli field remove`.

## Arguments that worked
The drop-on-shelf parameters of the pill's source position, plus:
- `drag-source`: `drag-drop-shelf`, `drop-target`: `drag-drop-none`, `is-dead-drop`: true
- `shelf-selection`: `[<shelfItemId>]` of the pill (from get-shelves on the shown worksheet)
- `field-encodings`: the pill's `fn` (with its encoding); without it the command does nothing
- `shelf-drag-source-position`: the pill's slot; `shelf-drop-target-position`: `none-shelf`, index 0

## Preconditions
- get-shelves lists the shelf items of the SHOWN worksheet only: show the sheet first (the grouped command does it and
  restores the active sheet). A Marks card pill needs `set-active-layer {worksheet, pane-spec}` for its pane.

## Traps
- `remove-fields-from-shelf` clears a whole shelf; `web-remove-shelf-pill` fails with an internal error in
  Desktop. Neither is used.

## Example

    tableau-cli field remove '{"field":"[<ds>].[none:Region:nk]","shelf":"rows"}' --sheet "Sheet 1"

## Filter pills
A pill on the Filters shelf is removed the same way, with `shelf-drag-source-position` `{"shelfType":"filter-shelf",
"shelfPosIndex":<index>}` and `shelf-selection` the shelf item id get-shelves lists under `filter-shelf`. This removes
the filter (also its card). `tableau-cli filter remove '{"field":"[<ds>].[none:Region:nk]"}' --sheet <sheet>` does it.
The filter pill's own menu (`Edit Filter...`, `Show Filter`) has no Remove item.
