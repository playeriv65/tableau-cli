Prefer: tableau-cli set create  (it builds the arguments for you; `tableau-cli set create --help` shows its body)

# tabdoc:create-set / create-fixed-set

## Use
Create a set (Data pane Create > Set; mark context menu Create Set). Use `tableau-cli set create`.

## Arguments that worked
- Empty set: `tableau-cli set create '{"field":"[<ds>].[none:Region:nk]"}' --sheet <sheet>` = `create-set {fn:"[<ds>].[Region]"}`;
  XML `<group caption='Region Set' user:ui-builder='filter-group'><groupfilter function='empty-level' member='[Region]'/>`.
- Members: `{"field":...,"members":["East","West"]}`: `select-by-value` (dimension-value-selection-models, caption
  `[<datasource caption>].[Region]`) then `create-fixed-set {}` (it takes the current selection) then
  `clear-selected-marks`. XML `ui-builder='lasso-group'` with `groupfilter function='union'` of `member` filters.
- `create-fixed-set {"selection":{"selectionType":"tuples","objectIds":[1,2]}}` also works; oriented-nodes selections
  fail with an internal error.

## Preconditions
- With members the worksheet shows the dimension (the marks are selected). The set is named `<Field> Set` (`Set 2`
  when taken); rename with `tableau-cli field set`.

## Traps
- Top N and condition sets: no command found (the Create Set dialog's Condition and Top tabs); `categorical-filter`
  on the set field only filters it.
- Sets and calculated fields change the data source: use a private session, not the shared one.

## Example

    tableau-cli set create '{"field":"[<ds>].[none:Region:nk]","members":["East","West"]}' --sheet <sheet>
