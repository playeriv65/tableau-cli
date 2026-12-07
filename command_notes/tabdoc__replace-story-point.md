Prefer: tableau-cli story set-point  (it builds the arguments for you; `tableau-cli story set-point --help` shows its body)

# tabdoc:replace-story-point

## Use
Drop a worksheet or dashboard on a story point (Story pane).

## Arguments that worked
- `storyboard`, `story-point-id` (from `get-storyboard`), `story-point-base`: the sheet name (worksheet verified).
  Saved XML: `<story-point captured-sheet="d7-a" id="1"/>`.

## Preconditions
- The sheet and the point exist. Works on the empty point and on a filled one.

## Traps
- Returns `{}`. The point's caption is kept. Set it with `tabdoc:edit-story-point-caption`.

## Example
    run tabdoc:replace-story-point '{"storyboard":"d7-story","story-point-id":1,"story-point-base":"d7-a"}'
