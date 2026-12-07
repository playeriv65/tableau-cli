Prefer: tableau-cli mark type  (it builds the arguments for you; `tableau-cli mark type --help` shows its body)

# tabdoc:set-primitive

## Use
The Marks card mark type list: sets the mark type of one pane's card. No catalogue entry: `run` sends it by
registry id. `tableau-cli mark type` runs the same command with the body checked.

## Arguments that worked
- `worksheet`: sheet name
- `pane-spec`: pane id; 0 = every pane (both measures of a dual axis), 1 or 2 = one measure's pane
- `primitive-type`: automatic, bar, line, area, square, circle, shape, text, pie, gantt, polygon,
  multipolygon (Map), heatmap (Density)

## Preconditions
- Works on an inactive worksheet.

## Traps
- An unknown `primitive-type` is silently Automatic.
- Encodings the new type lacks move to Detail (Shape on Bar, Size on Text).

## Example

    run tabdoc:set-primitive '{"worksheet":"Sheet 1","pane-spec":0,"primitive-type":"bar"}'
