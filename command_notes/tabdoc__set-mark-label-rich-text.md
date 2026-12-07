Prefer: tableau-cli mark label-text  (it builds the arguments for you; `tableau-cli mark label-text --help` shows its body)

# tabdoc:set-mark-label-rich-text

## Use
Label card > Text: the custom label text, as the label's rich text editor sets it. Stored as
`<customized-label><formatted-text><run ...>` in the pane.

## Arguments that worked
- `worksheet`, `pane-spec` (0 = All), `rich-text-content`: the editor's HTML, same as `set-worksheet-title-rich-text`:
  `<p style="white-space:pre-wrap"><span style="font-family:Arial; font-size:12pt; color:#0000ff">Lbl &lt;Rep&gt;</span></p>`.
- A field is written `&lt;Rep&gt;` or `&lt;SUM(Total)&gt;` (the editor's Insert menu text).

## Preconditions
- None; works on a worksheet that is not shown. It does not turn labels on: run `update-mark-labels-settings`.

## Traps
- A run takes only the attributes that differ from the label font (`change-label-font`): fontcolor and fontname are
  written per run; bold and italic that equal the label font are not.

## Example
    run tabdoc:set-mark-label-rich-text '{"worksheet":"Sheet 1","pane-spec":0,"rich-text-content":"<p style=\"white-space:pre-wrap\"><span>&lt;SUM(Total)&gt;</span></p>"}'
