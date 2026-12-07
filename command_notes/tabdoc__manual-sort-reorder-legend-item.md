Prefer: tableau-cli sort manual  (it builds the arguments for you; `tableau-cli sort manual --help` shows its body)

# tabdoc:manual-sort-reorder-legend-item

## Use
Moves one member of a manual sort before or after another, as dragging a member in the color legend does. It
works on the manual sort of any field of the worksheet, not only a legend. Prefer `tableau-cli sort manual`, which
shows the target worksheet, reads the member order after each move, and restores the original sort if any edit fails.

## Arguments that worked
- `worksheet`, `global-field-name` (`[<ds>].[none:Region:nk]`)
- `sort-range-value-start`: position (0-based, in the current manual order) of the member that moves
- `sort-range-value-end`: position of the member it moves next to; `insert-after`: false = before it, true = after
- Example: order Central, East, West; start 2, end 0, `insert-after` false gives West, Central, East.

## Preconditions
- The field already has a manual sort (`tabdoc:sort` `sort-by` `manual` with `sort-range-list`).
- The target worksheet is visible and has rendered its current sort. The grouped command restores the previous tab.

## Traps
- `tabdoc:manual-sort-reorder` (members by name) fails with HTTP 500 for every `source-item` form tried (plain,
  quoted, with `items-to-reorder`, with `visual-id-pres-model`). `manual-sort-reorder-by-indices` crashed Tableau
  with guessed indices (HANDOFF.txt); neither is used.

## Example

    run tabdoc:manual-sort-reorder-legend-item '{"worksheet":"Sheet 1","global-field-name":"[<ds>].[none:Region:nk]","sort-range-value-start":2,"sort-range-value-end":0,"insert-after":false}'
