Prefer: tableau-cli sheet title  (it builds the arguments for you; `tableau-cli sheet title --help` shows its body)

# tabdoc:set-worksheet-title-rich-text

## Use
Edit Title: sets the worksheet title text; one command for plain text, several paragraphs and styled runs.

## Arguments that worked
- `worksheet`: sheet name; `rich-text-content`: the rich text editor's HTML, one `<p>` per paragraph with its
  alignment, one `<span style="font-family:'Tahoma'; font-size:14pt; color:#c00000; font-weight:bold; font-style:italic">`
  per run. Plain text is `<p style="white-space:pre-wrap"><span>text</span></p>`.
- Tableau stores it as `<layout-options><title><formatted-text><run ...>` in the worksheet, with a run `Æ\n`
  between paragraphs.

## Preconditions
- A worksheet name. A dashboard name hangs the call (no dashboard title text command exists).

## Traps
- 1 undo step. It does not show a hidden title: run `tabui:view-title-card` for that.
- `tabdoc:reset-title {worksheet}` restores the default title.

## Example
    run tabdoc:set-worksheet-title-rich-text '{"worksheet":"Sheet 1","rich-text-content":"<p style=\"white-space:pre-wrap; text-align:center\"><span style=\"font-weight:bold\">Sales</span></p>"}'
