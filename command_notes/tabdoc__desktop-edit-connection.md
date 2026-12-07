Prefer: tableau-cli datasource repoint  (it builds the arguments for you; `tableau-cli datasource repoint --help` shows its body)
# tabdoc:desktop-edit-connection

## Use
Data > <data source> > Edit Connection...: changes the file of a file connection. `connection-name` is the
named-connection (`excel-direct.<id>`, `textscan.<id>`). Tableau opens its native open-file dialog
(`TableauFileDialog::GetOpenFilePath`); the bridge answers it with the path, which a plain `run` cannot do (the
guard closes the dialog and `run` fails with "Tableau showed a dialog").

## Arguments that worked
- `{"connection-name":"excel-direct.<id>"}` through `datasource repoint` (the dialog answered with the new path).

## Preconditions
- A private session; the data source has a file connection (Excel or text).

## Example
    datasource repoint '{"file":"sales.xlsx"}' --datasource "Orders (Stationary Company Sales-2)"

## Traps
- Use `datasource repoint '{"file":"<file name>"}' --datasource <caption>`: it also handles an extract. Edit
  Connection switches an extract off (`<extract enabled='false'>`) and keeps its file, which still names the old
  path; the operation removes it (Extract > Remove, "Remove the extract and delete the extract file."), makes it
  again and switches it on (Extract > Use Extract).
- A text file connection keeps `directory` and `filename` separately; both change.
