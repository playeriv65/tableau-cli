Prefer: tableau-cli sheet cards  (it builds the arguments for you; `tableau-cli sheet cards --help` shows its body)

# tabui:view-filters-shelf

## Use
Worksheet > Show Cards toggles: `tabui:view-rows-shelf`, `view-columns-shelf`, `view-marks-shelf`, `view-filters-shelf`,
`view-pages-shelf`, `view-caption-card`, `view-summary-card` (and `view-title-card`) are toggle menu actions without
arguments; `tabui:reset-cards` is Reset Cards. They carry a `workspace` object JSON cannot hold, so the bridge triggers
the menu action (`UI_COMMANDS` in tableau_desktop_ui.py; ids from the menu list of batch D6).

## Arguments that worked
`{}`. Each call flips one card; the window XML (`read window <sheet>`) lists `<card type="rows"/>`, `columns`, `marks`,
`filters`, `pages`, `caption`, `title` while shown. Verified: hide the five shelf cards and show the caption, then show
them again; `reset-cards` restores the default cards.

## Preconditions
The worksheet is shown (`run --show <sheet>`).

## Traps
- A blind call can flip a card the wrong way: use the `tableau-cli sheet cards {rows, columns, marks, filters, pages,
  caption: true|false}`, which reads the window first and toggles only the cards that differ.
- `view-summary-card` runs but leaves no `<card type="summary"/>` in the window XML, so its state cannot be read back and
  the grouped command leaves it out.
- The title card is the `tableau-cli sheet title` (`show`).

## Example
    tableau-cli sheet cards {"rows":false,"columns":false} --sheet "Sheet 1"
