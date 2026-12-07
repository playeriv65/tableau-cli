Prefer: tableau-cli dashboard create  (it builds the arguments for you; `tableau-cli dashboard create --help` shows its body)

# tabdoc:new-dashboard

## Use
Adds a blank dashboard tab (Dashboard > New Dashboard).

## Arguments that worked
- `{}`: creates `Dashboard N` and activates it.
- Optional (catalogue, not tried): `new-sheet` (name), `insert-at-end`, `is-flexible-layout`.

## Preconditions
- A workbook is open.

## Traps
- Returns `{}`; read the name with `read sheets`. Dashboard contents (zones, sheets) are a separate batch.

## Example
    run tabdoc:new-dashboard {}
