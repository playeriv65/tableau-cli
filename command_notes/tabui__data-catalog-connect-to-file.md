Prefer: tableau-cli datasource connect  (it builds the arguments for you; `tableau-cli datasource connect --help` shows its body)
# tabui:data-catalog-connect-to-file

## Use
Connects a data file to the open workbook (Data > New Data Source > Microsoft Excel / Text File).
Use `tableau-cli datasource connect '{"file":"<file name>"}'` with a file directly in the data directory.
The default is Downloads. Set `TABLEAU_DATA_DIR` to use another location. Use `datasource repoint` for an
existing connection.

## Arguments that worked
- `{"dsclass":"excel-direct","filepath":"C:/Data/sales.xlsx"}`; CSV: `"dsclass":"textscan"`.

## Preconditions
- A private session: the shared session refuses data connections.
- The file is packaged into the workbook only by a packaged save, and not at all while the data source has an extract.

## Traps
- Tableau stays on the Data Source page after the connection. The CLI (`run` and `datasource connect`) switches back
  with `tabdoc:change-workbook-ui-mode`; nothing more to do.
- It returns `{}`: read the datasource list for the result (`datasource connect` returns the new data source).
- The datasource caption is `<first sheet> (<file name>)`.

## Example
    datasource connect '{"file":"sales.xlsx"}'
    read datasources
