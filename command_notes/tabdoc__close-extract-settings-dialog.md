# tabdoc:close-extract-settings-dialog

## Use
**Use `tableau-cli datasource extract '{}' --datasource <name or caption>` instead of the sequence below** (verified
2026-11-18 on a plain Excel source and a plain CSV source in a private session; the saved .twbx holds one .hyper per
extracted source and `<extract enabled='true'>`). It triggers Data > <data source> > Extract Data... (`tabui:extract-ui`),
whose dialog is a web page without Qt buttons: closing it runs `tabdoc:extract {datasource, extract-attr (a pointer
JSON cannot carry)}` with the dialog's defaults, and the bridge reads `get-extract-history` back (row count). The file
is written at the next save (`workbook save-as` with `createExtract: true`). The old sequence below sets the extract
up without the dialog's own command, which is why it answered success and created nothing on Excel and CSV sources
(only the pivoted Survey text source took it). Options of the dialog (filters, aggregation, incremental) are not
reachable: the dialog is a web page.

Extract the data source (Data > data source > Extract Data..., Extract button). The extract is
made in two native steps: this command sets the extract up without the dialog, and the next save creates it.

## Arguments that worked
1. Filter store of the dialog: `run tabdoc:create-datasource-filter-store {"datasource":"<ds>","is-extract":true}`
   returns `filterStore.filterStoreId` (the dialog's own first calls, seen with the command recorder, are exactly
   this one and `get-datasource-filter-field-picker-model`).
2. `run tabdoc:close-extract-settings-dialog @file`, all of these are required (a missing one fails with 5A2418A2 and
   names it):
   `{"datasource":"<ds>","extract-filter-store-id":<id>,"commit-edits":true,"extract-should-execute-on-close":true,
   "is-extract-single-table-selected":true,"extract-should-aggregate":false,"extract-should-roll-up-dates":false,
   "extract-sampling-setting":0,"extract-sampling":0,"extract-current-selected-table":"<table>",
   "is-extract-incremental-refresh-enable":false,"extract-should-incremental-refresh":false}`
   `<table>` is the relation name (`Survey`, or `Pivot` after a pivot). It answers `{}`; the datasource is still not
   an extract and `get-extract-history` is empty: the extract is pending.
3. `tableau-cli workbook save-as '{"filePath":"<abs>.twbx","createExtract":true}'` (or `tableau-cli workbook save` with `createExtract`): Tableau
   asks "To save the workbook, you must either create the extract or click Cancel and use a Live connection." in a
   message box (title Pending Extract Creation); `createExtract` presses Create extract. Without it the save blocks
   on that box.
- Saved XML: `<extract count='-1' enabled='true' object-id='Pivot' units='records' user-specific='false'>` and the
  datasource `<connection class='hyper' dbname='Data/replica.twb Files/Survey (survey).hyper' ... tablename='Extract'>`
  with `<refresh-event refresh-type='create' rows-inserted='5'>`; the `.twbx` holds the `.hyper` file.

## Preconditions
- A connected, saved-to-a-run-directory session; private session (data source change, save). The extract is created
  at save, so saving to a `.twb` leaves the hyper beside it in the data folder, `.twbx` packages it.

## Traps
- Not reproducible on an Excel connection (a local workbook, and again on a fresh `data-catalog-connect-to-file` of an
  .xlsx in a private session, 2026-11-18): the sequence below answers `{}` at every step, but no Pending Extract
  Creation prompt appears, `get-extract-history` stays empty, and the saved .twbx has no `<extract>` and no .hyper
  (the source stays `excel-direct`). Tried: `extract-current-selected-table` as the relation name `Orders` and as the
  logical table id of `read datasource-tables` (`Orders_<hash>`), and `is-extract-single-table-selected` true and false.
  The sequence was verified only for the Survey text source (`textscan`). Treat an extract of an Excel source as not
  possible through the CLI; check the saved XML for `<extract` before relying on it.
- `launch-extract-settings-dialog` opens the real Extract Data dialog, which the UI guard closes, so it only shows
  the dialog; do not use it. Do not reuse a store id from an earlier launch: create a new store.
- `read datasources` shows `isExtract` false after the extract is created; read the saved XML instead.
- Not tried: aggregate/roll-up/sampling/incremental options, extract filters, `subrange-settings`.

## Example
    run tabdoc:create-datasource-filter-store {"datasource":"<ds>","is-extract":true}
    run tabdoc:close-extract-settings-dialog @close.json
    tableau-cli workbook save-as {"filePath":"C:/TableauCLI/out.twbx","createExtract":true}
