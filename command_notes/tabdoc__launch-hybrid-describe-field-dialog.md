# tabdoc:launch-hybrid-describe-field-dialog (field comments: unsupported)

## Use
Describe... in the Data pane field menu. Read-only: `get-describe-field-pres-model {fn, description-only}` returns
the field's HTML description (role, type, remote column, default aggregation, domain), with `description-only` true
or false alike.

## Arguments that worked
`run tabdoc:get-describe-field-pres-model {"fn":"[ds].[Sales]","description-only":false}` (read only).

## Preconditions
A field of a connected data source.

## Traps
- No Comment item under Default Properties in the field menu listing (`tableau-cli field menu {"field":"[Sales]","list":true}`).
- No catalogue command takes a field comment: `parameter-edit-comment` is parameters only, `show-commenting-ui` is
  the Tableau Server comments pane, `launch-hybrid-describe-field-dialog` opens a hybrid (web) dialog. The
  twb `<desc>` of a column has no native command reachable without the web Data pane or dialog, which are out of
  scope. Field comments are unsupported.

## Example
`tableau-cli field menu {"field":"[Sales]","list":true}`: 55 items, none with Comment.
