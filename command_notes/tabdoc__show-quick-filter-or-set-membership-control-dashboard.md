# tabdoc:show-quick-filter-or-set-membership-control-dashboard

## Use
Show or hide a filter card (or set control) of a worksheet in a dashboard: adds the filter zone to the dashboard.

## Arguments that worked
- `dashboard`, `worksheet`, `filter-field-name` (`[ds].[none:Field:nk]`), `membership-target` `filter`,
  `show-filter` true, `is-identity-filter` false (required although the catalogue lists it optional).
- Result: `<zone type-v2="filter" param="[ds].[...]" values="database" name="<worksheet>">` in the right-hand
  layout-flow, `{}`.

## Preconditions
- The worksheet is on the dashboard and has the filter. `--show <dashboard>`.

## Traps
- The card's mode (list, dropdown, slider...) is the zone's `mode` attribute and has no command in the catalogue
  (the filter card's menu builder is not registered either); not set here. Parameter and legend cards: see
  `tableau-cli parameter card`.

## Example
    run tabdoc:show-quick-filter-or-set-membership-control-dashboard '{"dashboard":"Dash","worksheet":"S","filter-field-name":"[ds].[none:Region:nk]","membership-target":"filter","show-filter":true,"is-identity-filter":false}' --show Dash
