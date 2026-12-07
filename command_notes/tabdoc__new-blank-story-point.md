Prefer: tableau-cli story add-point  (it builds the arguments for you; `tableau-cli story add-point --help` shows its body)

# tabdoc:new-blank-story-point

## Use
Story > New Blank Point.

## Arguments that worked
- `storyboard`: the story name. Appends an empty point and makes it the one shown; the id is the next number.

## Preconditions
- The story exists. A new story already holds one empty point (id 1).

## Traps
- Returns `{}`. Read ids with `tabdoc:get-storyboard {"storyboard":S,"all-storypoints":true}` (`storyPoints`,
  `flipboardNav.storypointNavItems`) or `read xml <story>` (`<story-point id=...>`).
- `tabdoc:delete-story-point {storyboard, story-point-id}` removes a point (verified).

## Example
    run tabdoc:new-blank-story-point '{"storyboard":"d7-story"}'
