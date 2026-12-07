# tabdoc:change-workbook-ui-mode

## Use
Switches Tableau between the Data Source page and the sheets (the Data Source tab and a sheet tab).

## Arguments that worked
- `{"ui-mode":"document","sheet-name":"Sheet 1"}`: leave the Data Source page and show that sheet.
- `ui-mode` is one of `data-tab`, `document`, `sheet-sorter`, `connect-to`; `sheet-name` (or `sheet-name-pm`) is optional.

## Preconditions
- None. `GET /v0/bridge/uiMode` (what the CLI asks) says `data-source` or `document`.

## Traps
- While Tableau shows the Data Source page, worksheet commands fail (00BF554A), `read image` answers 502 8F2A4D91,
  `read summary` and `get-categorical-legends` come back empty and `goto-sheet` does nothing.
- You do not need this command: after `tabui:data-catalog-connect-to-file` the CLI switches back by itself, and `run`,
  grouped commands and `read` of a sheet switch to document mode first whenever Tableau shows the Data Source page.

## Example
    run tabdoc:change-workbook-ui-mode {"ui-mode":"document","sheet-name":"Sheet 1"}
