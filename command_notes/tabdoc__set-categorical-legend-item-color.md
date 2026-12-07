Prefer: tableau-cli mark member-colors  (it builds the arguments for you; `tableau-cli mark member-colors --help` shows its body)

# tabdoc:set-categorical-legend-item-color

## Use
Colors of the members of a discrete field on Color (Edit Colors, or a legend item's color picker). Works for dimensions, date parts and Measure Names alike, because items are legend positions.
`tableau-cli mark member-colors` runs the whole sequence below from member names.

## Arguments that worked
1. `tabdoc:get-categorical-color-encoding {worksheet, field-vector: ["[ds].[none:Rep:nk]"]}` returns
   `categoricalColorEncoding.componentId` (the legend's id; it differs per field and sheet).
2. `tabdoc:get-categorical-legends {worksheet}`: each legend has `legendNames` (the field) and `colorLegendItems`
   `[{text, objectId, color}]` in legend order. `objectId` is the position.
3. `tabdoc:set-selected-legend-items {worksheet, component-id, item-indices: [4]}`: the legend selection.
4. `tabdoc:set-categorical-legend-item-color {worksheet, component-id, color: "#cfcfcf"}`: colors every selected item.
   Several indices in step 3 color several members at once.
- `tabdoc:reset-categorical-color-map {worksheet, component-id, apply-colors: true}` drops all member colors.

## Preconditions
- The field is on Color of the worksheet (the legend exists). Works on a worksheet that is not shown.

## Traps
- `item-index` of this command is ignored: the color goes to the current legend selection. Without step 3 it
  colors whatever was selected last.
- `set-categorical-legend-color` (no item) did nothing live; `set-categorical-item-colors` is the editor's commit and
  runs by itself as a sub-command (not needed).
- Legend text is what the legend shows: "Min. Total" for Measure Names, "2016" for YEAR(OrderDate).
- The colors are stored in the datasource's `<style-rule element="mark"><encoding attr="color">` as one `map` per
  member, all members written at once; Measure Names buckets are the field instance names, date parts the value.
- `assign-categorical-color-palette` with a guessed palette id raised Internal Error B8F4F62C; use the dialog's ids
  from `get-categorical-color-encoding` (`colorPalettes`).

## Example
    run tabdoc:set-selected-legend-items '{"worksheet":"Sheet 1","component-id":4,"item-indices":[4]}'
    run tabdoc:set-categorical-legend-item-color '{"worksheet":"Sheet 1","component-id":4,"color":"#cfcfcf"}'
    tableau-cli mark member-colors '{"field":"[federated.x].[yr:OrderDate:ok]","colors":[{"member":"2016","color":"#ff0000"}]}' --sheet "Sheet 3"
