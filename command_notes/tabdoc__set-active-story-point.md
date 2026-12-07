# tabdoc:set-active-story-point

## Use
Choose the point shown when the story opens (the active point is saved as `<flipboard active-id>`).

## Arguments that worked
- `storyboard`, `story-point-id`. Verified 1 -> 2 -> 1: `read xml <story>` shows `active-id` change each time.
- Optional `should-auto-capture`, `should-auto-revert` (not needed).

## Preconditions
- The point exists. `get-storyboard` reports `activeStoryPointId`.

## Traps
- `new-blank-story-point` already activates the new point, so set the active point last.

## Example
    run tabdoc:set-active-story-point '{"storyboard":"d7-story","story-point-id":1}'
