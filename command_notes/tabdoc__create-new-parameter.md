Prefer: tableau-cli parameter create  (it builds the arguments for you; `tableau-cli parameter create --help` shows its body)

# tabdoc:create-new-parameter

## Use
`tableau-cli parameter create` creates a workbook parameter. The bridge opens the native Parameter Edit Controller,
sends the `parameter-edit-*` commands to that controller, then commits with `commit-parameter-edits` and reads the
new parameter back. Use the returned `parameter` internal name in later calls.

## Arguments that worked
- All values: `{"caption":"Label","dataType":"string","domain":{"type":"any"},"value":"abc"}`.
- Range: use `min`, `max`, and `step` as strings. A date step also takes its `period`, such as `month`.
- List: set `members` as `[{"value":"East","alias":"East Coast"},{"value":"West"}]` and pick the current member
  through `value` or zero-based `valueIndex`.
- Boolean: omit `domain` and choose `valueIndex` 0 for true or 1 for false.
- `valueField` takes an existing calculated field of the same data type. Tableau evaluates it as the new parameter's value.

## Preconditions
- Use a private session. Parameters are workbook-wide.

## Traps
- The raw command opens the controller. The grouped command also edits, commits, and reads back the parameter.
- Tableau initially copies the last parameter's settings. The grouped command clears omitted range bounds,
  step, format, dynamic default field, and comment.

## Example
    tableau-cli parameter create '{"caption":"Top N","dataType":"integer","domain":{"type":"range","min":"1","max":"20","step":"1"},"value":"5"}'
    tableau-cli read parameters
