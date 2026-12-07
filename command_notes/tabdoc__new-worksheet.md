Prefer: tableau-cli sheet create  (it builds the arguments for you; `tableau-cli sheet create --help` shows its body)

# tabdoc:new-worksheet

## Use
Adds a blank worksheet (Worksheet > New Worksheet).

## Arguments that worked
- `{}`: the sheet is named `Sheet N` (first free number) and becomes the active sheet.
- Optional (catalogue, not tried): `new-sheet` (name), `insert-at-end`, `activate-new`.

## Preconditions
- A workbook is open. No dialog is showing.

## Traps
- Returns `{}`: read the new name with `read sheets`.

## Example
    run tabdoc:new-worksheet {}
    read sheets
