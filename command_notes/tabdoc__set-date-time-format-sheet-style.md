# tabdoc:set-date-time-format-sheet-style

## Use
Format pane > Axis > Scale > Dates (Short Date etc.) of a date axis. Writes
`<style-rule element="axis"><format attr="text-format" field="[ds].[tdy:OrderDate:qk]" value="m/d/yyyy"/>`.

## Arguments that worked
- `sheet`: worksheet name.
- `style-contexts`: `[{"element-instance-id":"","field-vector":["[ds].[tdy:OrderDate:qk]"],"style-element":"elementAxis",
  "style-scope":"fsNone","style-class":"dcNormal"}]` (`fsColumns` stored the same rule).
- `value-string`: `m/d/yyyy` (Short Date) or `*m/d/yyyy`; both stored as given.

## Preconditions
- A continuous date pill on Rows or Columns; `field-vector` names that pill's instance.

## Traps
- The render follows the system locale: on this machine a short date shows as `16年4月1日`, not `4/1/2016`. Check the
  stored `text-format`, not the label text.
- A month-truncated axis (`tmn`) kept its `2016年3月` labels; the labels changed on the day-level axis (`tdy`).
- After several formats set back to back, the next image export of that sheet failed ("Go to Support, 8F2A4D91")
  until the rule was cleared: `tabdoc:clear-sheet-style-attributes` with `style-attributes: ["saTextFormat"]`. It acts
  on the ACTIVE sheet, so `tabdoc:goto-sheet {"sheet": ...}` first.
- The field's default format (not the axis) is `tabdoc:set-default-date-time-format` (not tried).

## Example
    run tabdoc:set-date-time-format-sheet-style {"sheet":"Sheet 3","style-contexts":[{"element-instance-id":"","field-vector":["[ds].[tdy:OrderDate:qk]"],"style-element":"elementAxis","style-scope":"fsNone","style-class":"dcNormal"}],"value-string":"m/d/yyyy"}

Verified live: the XML rule above; no document import.
