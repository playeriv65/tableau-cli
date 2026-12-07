Prefer: tableau-cli sheet cell-size

# tabdoc:cell-size

## Use
Format > Cell Size: Bigger, Smaller, Wider, Narrower, Taller, Shorter. No catalogue entry: runs by registry id. The menu action `cell-size` (six items of one id) runs this
command; the arguments below were observed while triggering each menu item.

## Arguments that worked
`{"cell-size-change": "bigger"}`; values `bigger`, `smaller`, `wider`, `narrower`, `taller`, `shorter`. The UI also sends
`min-cell` 6 and `max-cell` 240; the command works without them. On a table, two `bigger` and one `wider` moved
`cell-w` 88 -> 104 and `cell-h` 22 -> 26 (`cell-q` 110 -> 130); `smaller` went back one step. Stored in the sheet style rule
`element="cell"`.

## Preconditions
The worksheet is shown (`run --show <sheet>`).

## Traps
- Each call is one step, not a size; read the result with `read xml` (`cell-w`, `cell-h`, `cell`, `cell-q`).
- Clear Manual Sizing (`tabdoc:clear-layout`) removes the cell rule again.

## Example
    sheet cell-size '{"direction":"bigger"}' --sheet "Sheet 1"
