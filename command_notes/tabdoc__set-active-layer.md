# tabdoc:set-active-layer

## Use
Selects the Marks card of a pane (the active layer) of a worksheet, so get-shelves lists that card's pills.

## Arguments that worked
- `worksheet`: sheet name
- `pane-spec`: pane id (0 = the All card; 1, 2, ... one measure's pane of a dual axis)

## Preconditions
- The worksheet must be the shown one for the get-shelves that follows.

## Traps
- The card stays selected until the next `set-active-layer`: later reads of `encoding-shelf` follow it.

## Example

    run tabdoc:set-active-layer '{"worksheet":"Sheet 1","pane-spec":0}'
