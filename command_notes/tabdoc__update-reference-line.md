# tabdoc:update-reference-line (unsupported: no effect)

## Use
Edit Reference Line (value, formula, label, tooltip). It runs and returns `{}` but changes nothing.

## Arguments that worked
None. Tried in a private session on a line, a band line and a distribution band: only `reference-line-label-type` +
`label`; formula group, scope, `reference-line-formula-type` `constant` + `constant-value`, `fn`; the dialog's full
argument set; `visual-id-pres-model` instead of `worksheet`; `enable-instant-analytics` true and false; after
`show-reference-line-ranged-editor` and before `close-ref-line-editor`. The XML and
`get-all-reference-line-pres-models` stay as added.

## Preconditions
A reference line added by `add-reference-line`.

## Traps
- The constant line's inline edit, `tabdoc:set-reference-line-constant-value reference-line-id=...` (the
  `simpleCommandModel` in the answer of `add-reference-line`), is not in the catalogue.
- Both look like edit-dialog commands that run in a dialog controller context; setting value or label needs
  reverse engineering (open). Colors, line and fill format work (tabdoc__add-reference-line.md).
- `close-ref-line-editor` is refused in the shared session.

## Example
    run tabdoc:update-reference-line {"worksheet":"S","reference-line-id":"refline0","reference-line-label-type":"custom","label":"Target"}   (no effect)
