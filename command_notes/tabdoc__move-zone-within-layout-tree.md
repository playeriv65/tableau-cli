# tabdoc:move-zone-within-layout-tree

## Use
Layout pane item hierarchy drag: Floating Order (front/back) of floating zones, and moving an item into a container.
`tabdoc:get-zone-z-order {dashboard, zone-id}` reads the order (`zoneZOrder`: 0 = bottom, higher = in front).

## Arguments that worked
- Floating order: `{"dashboard", "zone-id": A, "insert-before-zone-id": B}` puts A directly in front of B (live: order
  bottom to top [4,3,5]; A=5 before B=4 gave [4,5,3]; for the very front use the current top zone as B). The XML
  order follows (last zone = front).
- Into a container: `{"zone-id", "new-parent-zone-id": <container zone>}` (a blank moved into a vertical container).

## Preconditions
- For insert-before both zones share a parent; `zone-id` alone changes nothing.

## Traps
- A new parent that is not a container, `0`, or insert-before across different parents raises internal error
  C59C7821 / 91AD8877 / 31E3003C (the CLI reports the dialog; state unchanged).
- A floating zone moved into the tiled root layout-basic becomes its child and tiled.

## Example
    run tabdoc:move-zone-within-layout-tree '{"dashboard":"Dashboard 2","zone-id":5,"insert-before-zone-id":4}'
