Prefer: tableau-cli workbook undo  (it builds the arguments for you; `tableau-cli workbook undo --help` shows its body)

# tabdoc:undo

## Use
Edit > Undo. Takes back the last authoring step of the session (`undo-position` optional).

## Arguments that worked
- `{}`: after a sort was cleared (`tabdoc:sort` with `clear-sort`), the descending sort was back in the worksheet XML.

## Preconditions
- Something to undo.

## Traps
- Returns `{}` even with nothing to undo; read the sheet back.
- Reads (`get-shelves`) are no steps.

## Example
    run tabdoc:undo {}
