Prefer: tableau-cli sheet order  (it builds the arguments for you; `tableau-cli sheet order --help` shows its body)

# tabdoc:reorder-sheets

## Use
Moves tabs: the tabs at `sheet-tab-positions` (current indexes) are inserted before the original index
`position-to-insert-tabs-at`.

## Arguments that worked
`{"sheet-tab-positions":[2],"position-to-insert-tabs-at":0}` moves the tab at index 2 to the front.
Indexes come from the native sheet lists (`index`, `hidden`; hidden sheets count).

## Preconditions
Indexes below the number of sheets.

## Traps
- Several positions in one call move as a block in their current order; a full permutation in one call does
  nothing. To set an order: for each target slot i, move the tab now at its index to i (`tableau-cli sheet order`:
  `sheets` = every visible sheet once, hidden sheets keep their slots, the result is read back).
- Worksheets, dashboards and stories share one tab order.

## Example
    run tabdoc:reorder-sheets '{"sheet-tab-positions":[2],"position-to-insert-tabs-at":0}'
