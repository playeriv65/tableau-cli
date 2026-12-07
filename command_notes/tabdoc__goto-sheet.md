Prefer: tableau-cli sheet activate  (it builds the arguments for you; `tableau-cli sheet activate --help` shows its body)

# tabdoc:goto-sheet

## Use
Activates a sheet (clicks its tab). The sheet active at save time is the one shown on open.

## Arguments that worked
- `{"sheet": "Sheet 1"}`; `read sheets` marks it `active`.
- One of `sheet` or `window-id`.

## Preconditions
- The sheet exists.

## Traps
- You rarely need it: `run` shows the sheet its arguments name for the command (`--show` names another), `read image`
  shows its sheet, and grouped commands with `shown` do the same; each restores the previous sheet afterwards.
- On the Data Source page it does nothing; the CLI leaves that page first (`tabdoc:change-workbook-ui-mode`).
- new-worksheet, new-dashboard and new-storyboard also activate the new sheet: go back before saving if needed.

## Example
    run tabdoc:goto-sheet {"sheet":"1 - Simple Text"}
