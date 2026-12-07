Prefer: tableau-cli mark tooltip  (it builds the arguments for you; `tableau-cli mark tooltip --help` shows its body)

# tabdoc:set-custom-tooltip-rich-text

## Use
Tooltip card > Edit Tooltip: the tooltip text. Stored as `<customized-tooltip><formatted-text>` in the pane.

## Arguments that worked
- `worksheet`, `pane-spec` (0 = All), `rich-text-content` (the editor's HTML; fields as `&lt;Rep&gt;`,
  `&lt;SUM(Total)&gt;`; each `<span style="font-weight:bold">` is a run), and `tooltip-options`:
  `{"tooltipMode":"sticky","showButtons":true,"selectionRelaxation":"selection-relaxation-allow"}`.
- `tooltipMode`: `none` | `sticky` | `smooth`. It lands in `<tooltip-style tooltip-mode="sticky"/>` of the table.

## Preconditions
- None; works on a worksheet that is not shown.

## Traps
- `tooltip-options` is required by Tableau though the catalogue lists it as optional: without it the command fails
  with "Error in parameters ... missing: tooltip-options".
- Fields come out as `<[ds].[instance]>` in CDATA runs.

## Example
    run tabdoc:set-custom-tooltip-rich-text '{"worksheet":"Sheet 1","pane-spec":0,"tooltip-options":{"tooltipMode":"sticky","showButtons":true,"selectionRelaxation":"selection-relaxation-allow"},"rich-text-content":"<p style=\"white-space:pre-wrap\"><span style=\"font-weight:bold\">&lt;Rep&gt;</span></p>"}'
