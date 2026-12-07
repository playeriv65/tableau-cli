# tabdoc:change-label-font

## Use
Label card > Font: font, size, bold, italic, color of the mark labels.

## Arguments that worked
- `worksheet`, `is-auto`: false, `color-mode`: `clrm-user` (use the color given) | `clrm-auto` | `clrm-match` | `clrm-none`,
  `current-text-style`: `{"fontName":"Arial","fontSize":14,"fontWeight":"font-weight-bold","fontStyle":"font-style-italic","color":"#ff0000"}`.
- Stored as `<style-rule element="datalabel">` formats color-mode, font-family, font-size, color, font-style, font-weight.

## Preconditions
- None; no `pane-spec`.

## Traps
- A run of the label text (`set-mark-label-rich-text`) keeps only what differs from this style, so a bold label
  shows no `bold` in its runs.

## Example
    run tabdoc:change-label-font '{"worksheet":"Sheet 1","is-auto":false,"color-mode":"clrm-user","current-text-style":{"fontName":"Arial","fontSize":14,"color":"#ff0000"}}'
