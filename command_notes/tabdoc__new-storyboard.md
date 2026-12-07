Prefer: tableau-cli story create  (it builds the arguments for you; `tableau-cli story create --help` shows its body)

# tabdoc:new-storyboard

## Use
Adds a blank story tab (Story > New Story).

## Arguments that worked
- `{}`: creates `Story N` and activates it.
- Optional (catalogue, not tried): `new-sheet` (name), `position`, `insert-at-end`.

## Preconditions
- A workbook is open.

## Traps
- Returns `{}`; read the name with `read sheets`. The new story is the active sheet afterwards.

## Example
    run tabdoc:new-storyboard {}
