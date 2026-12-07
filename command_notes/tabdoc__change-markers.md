# tabdoc:change-markers

## Use
Marks card > Color > Effects > Markers (CIS 50, line markers on). No catalogue entry: it runs by registry id
(`UNREGISTERED_COMMANDS`). Recorded from the Color popup's `EnumSwatchGridWidget` (`__mark_mark-markers`) with
`tableau_command_recorder.py`.

## Arguments that worked
`{"markers-mode": "mmm_all"}`. Values: `mmm_all` (markers on), `mmm_none` (off), `mmm_default` (automatic). Stored in the
pane's `<style-rule element="mark">` as `mark-markers-mode` `all` / `none` / `auto`.

## Preconditions
The worksheet is shown (`run --show <sheet>`); it applies to the active Marks card layer (`set-active-layer` first for a
dual axis pane). Only a line mark shows the markers.

## Traps
- The popup itself is not needed and cannot be committed by typing: its Qt controls emit the command only through their own
  signals (see `change-alpha-level`). Do not drive the popup.

## Example
    run --show "Sheet 1" tabdoc:change-markers {"markers-mode":"mmm_all"}
