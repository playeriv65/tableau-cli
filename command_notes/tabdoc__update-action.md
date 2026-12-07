Prefer: tableau-cli action edit  (it builds the arguments for you; `tableau-cli action edit --help` shows its body)

# tabdoc:update-action

## Use
Replace an existing Go to Sheet, Filter or Highlight action's settings. The grouped command commits the change
and verifies the new settings with the same internal id.

## Arguments that worked
Use the same body as `tableau-cli action create` plus the action `id` from its result or `get-actions`.
Pass the full desired settings. The action retains its kind and enabled state.

## Preconditions
- Use a private session and an existing action id.

## Traps
- Omitted optional settings take the `action create` defaults.

## Example
    tableau-cli action edit '{"id":"[Action1_c4d30ee29ad749dbb4d44da451d9acd8]","kind":"go-to-sheet","caption":"Open details","sourceSheet":"Sales","target":"Details","activation":"select"}'
