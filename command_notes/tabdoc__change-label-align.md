# tabdoc:change-label-align

## Use
Label card > Alignment: horizontal and vertical alignment of the mark labels.

## Arguments that worked
- `worksheet`, `is-auto`: false, `current-text-style`: `{"halign": "h-align-left|h-align-center|h-align-right|h-align-auto",
  "valign": "v-align-bottom|v-align-center|v-align-top|v-align-auto"}`.
- Stored as `<style-rule element="cell"><format attr="text-align" value="center"/><format attr="vertical-align" value="center"/>`
  in the pane style.

## Preconditions
- None; no `pane-spec` (acts on the sheet's panes).

## Traps
- Send both `halign` and `valign`. `is-auto` true with the `*-auto` values gives `auto` (the default).

## Example
    run tabdoc:change-label-align '{"worksheet":"9 - Waterfall","is-auto":false,"current-text-style":{"halign":"h-align-center","valign":"v-align-center"}}'
