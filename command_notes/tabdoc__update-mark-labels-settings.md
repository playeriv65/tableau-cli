Prefer: tableau-cli mark labels  (it builds the arguments for you; `tableau-cli mark labels --help` shows its body)

# tabdoc:update-mark-labels-settings

## Use
Label card: show labels and "Marks to Label" (All, Selected, Highlighted, Line Ends, Min/Max),

## Arguments that worked
`worksheet`, `pane-spec` (0 = All), `mark-labels-specification` (keys are jsonName):
- `markLabelsVisibility`: `mlv-visible` | `mlv-hidden` | `mlv-use-current`; `markLabelsVisibilityChanged`: true.
- `markLabelsMode`: `mlm-default` (all) | `mlm-selection` | `mlm-highlight` | `mlm-line-ends` | `mlm-range`
  (min/max) | `mlm-most-recent`.
- `cullLabels`: true = Allow labels to overlap marks is off.
- Line ends: `labelLineEndFirst`, `labelLineEndLast`. Min/Max: `labelMarkMin`, `labelMarkMax`.
Stored as `mark-labels-show|mode|cull|line-first|line-last|range-min` formats in the pane's mark style-rule.

## Preconditions
- None; works on a worksheet that is not shown.

## Traps
- A view with several panes (two measures side by side, a dual axis) keeps the label settings per pane. `pane-spec` 0
  reaches the default pane only: `cullLabels: false` stayed true in panes 1, 2, ..., so Tableau culled every label that
  touches a mark or another label and a bar chart came out with few or no labels. `tableau-cli mark labels
  '{"show":true,"overlap":true}' --sheet S` sets every pane the worksheet lists (overlap true = `cullLabels` false);
  checked live: with overlap off in the panes 8 of 22 labels showed, with it on all 22.
- Leaving out `markLabelsVisibility` hides the labels (it is not "keep"): always send `mlv-visible`, `mlv-hidden` or
  `mlv-use-current`.
- Leaving out `cullLabels` writes false. Send it (true is Tableau's default).
- A format Tableau holds at its default may be missing from the XML (line-first true, range-max true).

## Example
    run tabdoc:update-mark-labels-settings '{"worksheet":"S3 - Costliest Markets","pane-spec":0,"mark-labels-specification":{"markLabelsVisibility":"mlv-visible","markLabelsVisibilityChanged":true,"markLabelsMode":"mlm-line-ends","cullLabels":true,"labelLineEndFirst":true,"labelLineEndLast":true}}'
