Prefer: tableau-cli workbook redo  (it builds the arguments for you; `tableau-cli workbook redo --help` shows its body)

# tabdoc:redo

## Use
Edit > Redo. Repeats the step the last undo took back (`undo-position` optional).

## Arguments that worked
- `{}`: after the undo above, the sort was cleared again.

## Preconditions
- An undo came before and no new edit since.

## Traps
- Returns `{}` even with nothing to redo; read the sheet back.

## Example
    run tabdoc:redo {}
