# tabdoc:hide-zone

## Use
Removes zones from a dashboard: Remove from Dashboard on a sheet, legend, text, blank or container.

## Arguments that worked
- `dashboard`, `zone-id`; `zone-ids` (list) removes more in the same call (live: `zone-id` 3 with `zone-ids`
  [3,4,6,8] removed all four).

## Preconditions
- The dashboard must be the shown sheet. On a dashboard that is not active the call answers `{}` and removes
  nothing (live, a legend). Run it as `run tabdoc:hide-zone '{...}' --show "<dashboard>"`; the active sheet is
  restored afterwards.

## Traps
- Removing the last tiled item leaves the container; floating items vanish.
- 1 undo step. `delete-orphans` is optional.

## Example
    run tabdoc:hide-zone '{"dashboard":"Dashboard 2","zone-id":7}' --show "Dashboard 2"
