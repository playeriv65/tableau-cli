# tabdoc:show-title

## Use
Sets title visibility with an explicit boolean. invokeCommand accepts it, but the UI's Worksheet > Show Title runs
`tabui:view-title-card` (a toggle); prefer that.

## Arguments that worked
`worksheet`, `show-title` (bool).

## Preconditions
A worksheet name.

## Traps
- Showing re-adds the title to the Columns strip, unlike a new sheet, where it has its own strip.
- A repeated show adds an undo step: check the state first.

## Example
    run tabdoc:show-title '{"worksheet":"Sheet 1","show-title":false}'
