# tabdoc:clear-layout

## Use
Format > Clear Manual Sizing (the menu action `clear-layout`). No catalogue entry: runs by registry id; no arguments.

## Arguments that worked
`{}`. On a table with cell sizes set by `cell-size`, the `<style-rule element="cell">` and `aspect` rules were removed.
The `tableau-cli sheet style` with `elementTableDiv` and value null clears one attribute instead (D6).

## Preconditions
The worksheet is shown (`run --show <sheet>`). The menu action is disabled until the sheet has a manual size; the
command still returns `{}` on a sheet without one.

## Traps
- Sizes stored by `resize-header-web` and `resize-pane` are cleared too.

## Example
    run --show "Sheet 1" tabdoc:clear-layout {}
