# tabdoc:view-data-highlighter

## Use
Show or hide a Highlighter card of a worksheet (Worksheet > Show Highlighter > field).
Highlighting members is `tabdoc:highlight-items` (below).

## Arguments that worked
- `worksheet`, `global-field-name`: `"[ds].[none:Rep:nk]"` (a discrete dimension instance), `state`: true | false.
  Show adds `<card param="[ds].[none:Rep:nk]" type="highlighter"/>` to the right edge strip of the window
  (`read window <sheet>`); `state: false` removes it.
- Highlight members: `tabdoc:highlight-items {"worksheet":..., "fn":"[ds].[none:Rep:nk]", "object-ids":[1,3]}`; the
  ids are `objectId` of `tabdoc:get-data-highlighter-pres-model {"worksheet":..., "fn":..., "include-item-set":true}`.
  Result in `read window`: `<highlight field=... type="highlight"><bucket-selection><bucket>"Gill"</bucket>...`.
- By text: `tabdoc:highlight-items-by-pattern-match {"worksheet", "fn", "value-string":"Sm"}` (stores pattern="Sm").
- Clear: `tabdoc:clear-highlighting {"worksheet", "fn"}`.

## Preconditions
- A discrete dimension instance; the highlighter card was shown for the highlight calls tried.

## Traps
- Highlight state lives in the window viewpoint, not in the worksheet XML.
- `tabdoc:highlight-worksheet {"worksheet"}` returned `{}` and changed nothing visible.

## Example
    run tabdoc:view-data-highlighter {"worksheet":"d6-a","global-field-name":"[federated.1stationary0000000000000].[none:Rep:nk]","state":true}

Verified live: card shown and hidden, two members highlighted, cleared; no document import.
