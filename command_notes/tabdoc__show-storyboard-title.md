# tabdoc:show-storyboard-title

## Use
Dashboard > Show Title and Story > Show Title: a toggle that adds or removes the title zone (`type-v2="title"`).

## Arguments that worked
- `dashboard`: the dashboard or story name (a story is passed as `dashboard`). Live both ways on a story and on a
  dashboard: first call adds the title zone, the next removes it.

## Preconditions
- None. A new story and a new dashboard start with the title off.

## Traps
- A toggle: read `read xml <sheet>` (works for stories) for a `type-v2="title"` zone.
- Title text: `tabdoc:set-zone-rich-text` on the title zone.

## Example
    run tabdoc:show-storyboard-title '{"dashboard":"Story 1"}'
