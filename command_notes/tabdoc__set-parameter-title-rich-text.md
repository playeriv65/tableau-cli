# tabdoc:set-parameter-title-rich-text

## Use
Edit Title of a parameter card on a dashboard (and the same title of the card on a worksheet).

## Arguments that worked
- `dashboard`, `parameter-name` (`[Parameters].[Parameter 1]`), `rich-text-content`: the same HTML as
  `tabdoc:set-zone-rich-text` (`<p style="white-space:pre-wrap; text-align:center"><span style="font-family:'Arial';
  font-size:16pt; color:#cc0000; font-weight:bold">Pick a multiplier</span></p>`).
- Result in the dashboard XML: the card's `paramctrl` zone gets `custom-title="true"` and
  `<formatted-text><run bold="true" fontalignment="1" fontcolor="#cc0000" fontname="Arial" fontsize="16">...</run>`.

## Preconditions
- A parameter that exists and has a card on the dashboard (adding a sheet that uses the parameter adds the card,
  `mode` slider or type_in). Run with `--show <dashboard>`. Created and verified on 4-2-Parameters.

## Traps
- The worksheet's own XML is unchanged; the title lives in the dashboard zone.
- `tabdoc:launch-parameter-title-rich-text-editor` opens the dialog; do not use it.

## Example
    run tabdoc:set-parameter-title-rich-text '{"dashboard":"Dash","parameter-name":"[Parameters].[Parameter 1]","rich-text-content":"<p style=\"white-space:pre-wrap\"><span style=\"font-size:16pt\">Pick</span></p>"}' --show Dash
