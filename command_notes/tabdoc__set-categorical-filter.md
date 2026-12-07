Prefer: tableau-cli filter wildcard (it creates a missing filter and verifies the saved pattern)

# tabdoc:set-categorical-filter

## Use
Apply the Filter dialog's Wildcard tab to an existing categorical filter. The wildcard replaces the member selection.

## Arguments that worked
- `worksheet` and `fn`, the full field reference of the existing Filters shelf pill.
- `categorical-filter-pattern-update` with `filterPatternType` (`contains`, `starts-with`, `ends-with`, `exact-match`),
  `patternFilterString`, and `isPatternExclusive`. Clear the wildcard with an empty pattern and `useAllWhenPatternEmpty: true`.

## Preconditions
The field already has a categorical filter. `tableau-cli filter wildcard` creates it when needed.

## Traps
- Re-submitting an identical pattern can raise Tableau error 8F81A52F. Read the current settings before applying it.
- Changing the pattern resets any Top limit or Condition on the filter. The grouped command requires setting the
  wildcard first. Adding a Top limit or Condition afterward preserves the wildcard.

## Example

    filter wildcard '{"field":"[<ds>].[none:Item:nk]","pattern":"Pen","match":"contains"}' --sheet "Sheet 1"
