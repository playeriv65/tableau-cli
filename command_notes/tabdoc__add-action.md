Prefer: tableau-cli action create  (it builds the arguments for you; `tableau-cli action create --help` shows its body)

# tabdoc:add-action

## Use
Build `ActionSpecificationPresModel` for a Go to Sheet, Filter or Highlight action. The grouped command commits
the change and reads it back. Its result includes the action's internal `id`, `caption` and `kind`.

## Arguments that worked
- All three kinds take `caption`, `target`, `sourceSheet`, `sourceDashboard` or both, and optional `activation`
  (`select`, `hover` or `menu`). Set `excludeSourceSheets` to exclude worksheets from a dashboard source.
- `go-to-sheet`: `target` is the destination tab. Optional `singleSelect` restricts activation to one mark.
- `filter`: `target` is a sheet or dashboard to filter. Optional `excludeTargetSheets` lists excluded worksheets.
  `clearSelection` takes `show-all` (default), `do-nothing` or `exclude-all`. Optional `singleSelect` restricts
  activation to one mark. With no `fields`, the filter uses all fields. Selected fields take bracketed column
  names and their internal `datasource` name. `sourceFieldsByName` uses unqualified column names on the source side.
- `highlight`: optional `fields` are field captions. Without `fields`, `highlightBy` takes `all-fields` (default)
  or `dates-and-times`. Optional `excludeTargetSheets` lists excluded worksheets. `clearSelection` takes `show-all`
  (default) or `do-nothing`.

## Preconditions
- Use a private session. Workbook actions are shared state.

## Traps
- The native `add-action` command stages the action. `commit-action-changes` commits it.
- `get-actions` returns action ids and summaries. `read actions` includes the saved target and field mappings.

## Example
    tableau-cli action create '{"kind":"go-to-sheet","caption":"View details","sourceSheet":"Sales","target":"Details","activation":"menu"}'
    tableau-cli run tabdoc:get-actions '{}'
