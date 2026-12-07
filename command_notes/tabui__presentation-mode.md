Prefer: tableau-cli workbook presentation  (it builds the arguments for you; `tableau-cli workbook presentation --help` shows its body)

# tabui:presentation-mode

## Use
The native Tableau Desktop Presentation Mode action. The grouped operation reads
`tabui:get-is-presentation-mode` before toggling and verifies the requested state
afterward. It is available in private sessions.

## Arguments that worked
`workbook presentation '{"enabled":true}'` enters presentation mode.
`workbook presentation '{"enabled":false}'` leaves it.

## Preconditions
Use a private session with an open workbook.

## Traps
The menu action is a toggle and has no arguments. It changes the Desktop window
state rather than the saved workbook. The CLI groups it with a state check.

## Example

    tableau-cli workbook presentation '{"enabled":true}'
