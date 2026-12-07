Prefer: tableau-cli mark size  (it builds the arguments for you; `tableau-cli mark size --help` shows its body)

# tabdoc:set-mark-size

## Use
The Marks card Size slider of one pane. Stored as `<format attr="size" value="3"/>` in the pane's
`<style-rule element="mark">`.

## Arguments that worked
- `worksheet`, `mark-scale` (float: 1 is the default size, 0.5 smaller, 3 larger), `pane-spec` (pane id; 0 = All).

## Preconditions
- Works on a worksheet that is not shown.

## Traps
- `pane-spec` 1 on a one-pane sheet is accepted too. No range check: Tableau stores the number given.
- `get-mark-size-options-pres-model {worksheet}` reads the slider's options (alignment, units).
- `change-line-pattern {worksheet, pane-spec, line-pattern: "dashed"}` is the Path line type; it writes
  `mark-line-pattern` the same way.

## Example
    run tabdoc:set-mark-size '{"worksheet":"12 - Pie Chart","mark-scale":3,"pane-spec":0}'
