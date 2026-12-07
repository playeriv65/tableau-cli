Prefer: tableau-cli workbook save  (it builds the arguments for you; `tableau-cli workbook save --help` shows its body)

# tabdoc:save (refused; use `tableau-cli workbook save`, save-as, export)

## Use
`run` refuses every save, save-as and export command (rules `denylist`): a raw one can overwrite the input workbook
or write anywhere. The File menu is reached by three grouped commands with guards.

## Arguments that worked
- `tableau-cli workbook save {}`: Save in place; the workbook is the session's copy (or the last save-as file).
- `tableau-cli workbook save-as {"filePath":"<abs>.twbx"}` (or .twb): live, a 3.1 MB .twbx holding the .twb and the data files.
- `tableau-cli workbook export {"format":"pdf|powerpoint|packaged-workbook|prior-version","filePath":"<abs>","targetVersion":"2024.1"}`:
  live pdf and packaged-workbook.

## Preconditions
- save and save-as write inside the session directory or its parent run directory; export only inside the session
  directory. A path that already exists is refused unless it is the session's workbook or a file this session wrote
  (cli-calls.jsonl): an input file is never overwritten.

## Traps
- save-as re-points the session at the new file; later `save` writes there.
- The result reports the file's size; a success without the file exits 1.
- One packaged-workbook export right after a pdf export answered a Tableau "error report" dialog (exit 1) although the
  file was written and valid; the repeat succeeded. Check the file when it happens.
- Sheet pictures are `read image`, not export.

## Example
    tableau-cli workbook save-as {"filePath":"C:/TableauCLI/session/out.twbx"}
