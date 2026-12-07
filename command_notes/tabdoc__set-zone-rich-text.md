Prefer: tableau-cli dashboard set-text  (it builds the arguments for you; `tableau-cli dashboard set-text --help` shows its body)

# tabdoc:set-zone-rich-text

## Use
Edit Text of a dashboard text object, and of the dashboard title zone (that one is stored in
`<layout-options><title>`). Same HTML as `tabdoc:set-worksheet-title-rich-text`.

## Arguments that worked
- `dashboard`, `zone-id`, `rich-text-content`: one `<p style="white-space:pre-wrap; text-align:center">` per
  paragraph, one `<span style="font-family:'Arial'; font-size:48pt; color:#555555; font-weight:bold">` per run.
- Text box: stored as `<formatted-text><run bold fontcolor fontname fontsize>`. Title: `<run bold fontalignment
  fontsize>` in layout-options. Renders matched (48 pt bold grey in a text box; centered 20 pt title).

## Preconditions
- A text zone (add-object-to-dashboard zone-type text) or the title zone (`tabdoc:show-storyboard-title` adds it).

## Traps
- A whitespace-only run is dropped. The text zone gets `forceUpdate="true"`. 1 undo step.
- A parameter card's title is a different command, `tabdoc:set-parameter-title-rich-text {parameter-name,
  rich-text-content, dashboard}`; not run live (the workbook had no parameter and creating one is batch E3).

## Example
    run tabdoc:set-zone-rich-text '{"dashboard":"Dashboard 1","zone-id":3,"rich-text-content":"<p style=\"white-space:pre-wrap\"><span style=\"font-size:24pt\">12%</span></p>"}'
