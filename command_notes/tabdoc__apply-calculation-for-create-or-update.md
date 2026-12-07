Prefer: tableau-cli calc create  (it builds the arguments for you; `tableau-cli calc create --help` shows its body)

# tabdoc:apply-calculation-for-create-or-update

## Use
Calculated Field dialog's OK: creates a calculated field, or updates the one with the same caption.
Use `tableau-cli calc create` (validates first).

## Arguments that worked
`tableau-cli calc create '{"datasource":"<name or caption>","caption":"Band Width","formula":"MAX([Total])-MIN([Total])"}'`
Raw: `{"datasource":"<internal name>","calculation-formula":...,"calculation-caption":...,"aa-side-pane-notification-type":"none"}`.
Result in the datasource: `<column caption='Band Width' datatype='real' name='[Calculation_...]' role='measure'>`.

## Preconditions
- The datasource exists; the formula uses its fields.

## Traps
- A formula with a syntax error or an unknown field is saved as a broken field ("Bad"). The grouped command checks
  `get-calc-details-pres-model-for-formula` (`errorMsgs`) first; a raw call does not.
- Same caption = edit: the formula is replaced, no second field. `tabdoc:update-calculation` with the same caption
  also edits; with `new-calculation-caption` it changed nothing. Rename with `tableau-cli field set '{"field":"[Calculation_...]","caption":"New"}' --datasource ...`.
- Role and data type follow from the formula (aggregates give a real measure).

## Example
See Arguments.
