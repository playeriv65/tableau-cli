Prefer: tableau-cli sheet title  (it builds the arguments for you; `tableau-cli sheet title --help` shows its body)

# tabdoc:reset-title

## Use
Restores the default worksheet title (removes the custom `<title>` formatted text).

## Arguments that worked
`worksheet`: the sheet name.

## Preconditions
A worksheet name.

## Traps
Does not change title visibility.

## Example
    run tabdoc:reset-title '{"worksheet":"Sheet 1"}'
