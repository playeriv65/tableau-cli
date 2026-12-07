Prefer: tableau-cli axis title

# tabdoc:set-axis-title

## Use
Edit Axis > Title: rename the axis title of a continuous axis, or blank it.
Registered in the External API, so `invokeCommand` runs it directly. It writes
`<style-rule element="axis"><format attr="title" class="0" field=... scope="rows|cols" value=.../>`.

## Arguments that worked
- `visual-id-pres-model`: `{"worksheet": "Sheet 1"}` (or `worksheet`; exactly one of the two).
- `fn`: the axis field instance, `[datasource].[sum:Total:qk]`.
- `axis-orientation`: `o-vert` for an axis on Rows (vertical axis), `o-horiz` for one on Columns.
- `duplicate-index`: `0` (the first axis of that field; dual-axis copies count up).
- `axis-title`: the new text; `""` blanks the title (stored as `value=""`, the axis shows no title).

## Preconditions
- The field is on Rows or Columns as a continuous (measure) pill; the axis does not need to be visible.
- Works on an inactive worksheet.

## Traps
- A second title, or a title for an axis hidden by `saDisplayHeader`, is stored but invisible.
- The title text replaces the automatic one (`Total`). Restoring the automatic title was not tried
  (`clear-field-for-dynamic-axis-title` is the dynamic-title command, not that).
- Tableau opens an Edit Axis dialog for this command and shows it after the command has returned. The bridge waits for
  it (up to 2 s) and closes it, so the next command does not meet "Tableau showed a dialog: Edit Axis [...]".
- Title font and color are the `elementAxisTitle` style (set-sheet-style-*), not this command.

## Example
```json
{"namespace": "tabdoc", "command": "set-axis-title", "parameters": {
  "visual-id-pres-model": {"worksheet": "Sheet 1"}, "fn": "[federated.1stationary0000000000000].[sum:Total:qk]",
  "axis-orientation": "o-vert", "duplicate-index": 0, "axis-title": "Total Sales"}}
```
Verified live: the saved .twb holds `title ... value='Total Sales'`, the render shows the new
title; with `""` the stored value is empty. No document import.
