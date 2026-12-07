Prefer: tableau-cli workbook save-as  (it builds the arguments for you; `tableau-cli workbook save-as --help` shows its body)

# tabdoc:save-as (refused; use `tableau-cli workbook save-as`)

## Use
Raw Save As is refused by `run`. `tableau-cli workbook save-as {"filePath": "<abs>.twbx"}` does it with the destination guard.

## Arguments that worked
- `{"filePath":"C:/TableauCLI/session/saved.twbx"}`: file written, session continues on it.

## Preconditions
- Inside the session or run directory; not an existing input file (see tabdoc:save).

## Traps
- Refused paths exit 3 before Tableau is contacted: outside the directories, an existing file, the wrong extension.

## Example
    tableau-cli workbook save-as {"filePath":"C:/TableauCLI/session/saved.twbx"}
