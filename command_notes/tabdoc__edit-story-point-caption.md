# tabdoc:edit-story-point-caption

## Use
Story point caption text (the box above the point).

## Arguments that worked
- `storyboard`, `story-point-id`, `story-point-caption`: text. Saved XML `<story-point caption="First point" .../>`.

## Preconditions
- The point exists.

## Traps
- Font and colour of captions: `tabdoc:set-sheet-style-*` with `elementStoryPointCaption` (see
  `tabdoc__set-sheet-style-color.md`). Width: `tabdoc:set-story-point-caption-width {storyboard, w}`.

## Example
    run tabdoc:edit-story-point-caption '{"storyboard":"d7-story","story-point-id":1,"story-point-caption":"First point"}'
