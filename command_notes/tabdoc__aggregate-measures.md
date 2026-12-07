Prefer: tableau-cli sheet aggregate  (it builds the arguments for you; `tableau-cli sheet aggregate --help` shows its body)

# tabdoc:aggregate-measures (Analysis > Aggregate Measures)

## Use
Toggles Aggregate Measures of a worksheet. Off shows one mark per row of the data.
Run by registry id (`UNREGISTERED_COMMANDS`, not in the catalogue). XML: `<aggregation value="false"/>` in the sheet's
`<view>`; on is `value="true"`.

## Arguments that worked
- `{}` with `--show <sheet>` (it acts on the shown sheet; no parameters).

## Preconditions
- The sheet is shown (`--show <sheet>`).

## Traps
- A toggle with no on/off argument: read `<aggregation value=...>` from `read xml` before and after. A new sheet may
  have no `<aggregation>` element (on).
- The state is per sheet, not per workbook; it ran in a private session only because the entry was new, not because
  of global state.

## Example
    run tabdoc:aggregate-measures {} --show "Sheet 1"
Verified live: `<aggregation value="false"/>`, the render becomes one mark per row; back on
with a second call.
