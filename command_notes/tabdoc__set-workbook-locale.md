Prefer: tableau-cli workbook locale  (it builds the arguments for you; `tableau-cli workbook locale --help` shows its body)

# tabdoc:set-workbook-locale

## Use
File > Workbook Locale > <language>. The locale is stored per workbook (`<workbook locale='en_US'>`) and drives date
and number formats and the names of date parts: a quarter reads `Q1` under en_US, `1季度` under a Chinese Windows
region. Prefer `tableau-cli workbook locale '{"locale":"en_US"}'`.

## Arguments that worked
- `{"locale":"en_US"}`: a code of `tabdoc:get-locale-options` (`localeOptions`, with `localeDisplayNames` in the same
  order). One of `locale` or `index` (position in that list) is required.

## Preconditions
- None. The command is not in the API catalogue: the CLI runs it by its registry id (UNREGISTERED_COMMANDS), found by
  triggering the menu item with the command recorder (the "Automatic (User Locale)" item runs it with no argument and
  answers "one required:(index locale)").

## Traps
- The setting is per workbook and is saved with it; a session started with `--language en_US` sets en_US right after
  the workbook opens, unless the workbook already has a locale.

## Example
    workbook locale {"locale":"en_US"}
