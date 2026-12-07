Prefer: tableau-cli sheet title  (it builds the arguments for you; `tableau-cli sheet title --help` shows its body)

# tabui:view-title-card

## Use
Worksheet > Show Title. A toggle without arguments: it flips the shown worksheet's title card. This is the command
the UI runs (recorded with tableau_command_recorder.py); tabdoc:show-title is not what the menu runs.

## Arguments that worked
None. Run it as the Worksheet menu action: `DesktopUi.run_command("183b455b0ac356c6")` (bridge: `UI_COMMANDS` in
tableau_desktop_ui.py, step name `view-title-card`, parameters `{}`).

## Preconditions
- The worksheet is the shown (active) sheet.
- Read the state first and toggle only when it differs: the worksheet window XML has `<card type='title'/>` while
  the title is shown.

## Traps
- invokeCommand and the registry-id forwarding (`tableau_data_pane`) cannot run it: the command declares a
  `workspace` parameter (an object with no JSON form), and Tableau answers "Error in parameters for command
  'view-title-card' missing: workspace". Only the menu action supplies it.
- A repeated toggle flips back, so a blind "hide" can show the title.
- Hiding or showing counted 2 undo steps live.
- Showing puts the title card back at the end of the window's cards.

## Example
`tableau-cli sheet title` with body `{"show": false}` (hides it when shown, does nothing when already hidden).
