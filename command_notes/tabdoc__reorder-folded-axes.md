Prefer: tableau-cli axis marks-to-front

# tabdoc:reorder-folded-axes

## Use

Move Marks to Front or Move Marks to Back on a dual-axis worksheet. The command reverses the marks' draw
order while retaining the shelf order, pane IDs and axis assignments.

## Arguments that worked

- `visual-id-pres-model` is `{"worksheet":"<sheet>","dashboard":""}`.
- `selection` is `{"selectionType":"oriented-nodes","orientedNodeReferences":[{"nodeReference":{"fn":"[<ds>].[sum:Sales:qk]","duplicateIndex":0},"pageReference":{},"axisOrientation":"o-vert"}]}` for a vertical axis.
  Use `o-horiz` for a horizontal axis.

## Preconditions

The grouped command needs one dual axis and a field with a unique instance reference on that shelf.

## Traps

The command toggles `<style-rule element="axis"><format attr="render-fold-reversed" value="true|false"/></style-rule>`.
The primary marks draw last with `true`, and the secondary marks draw last with `false` or when the format is absent.
The grouped command takes the field to draw last and sends the toggle only when necessary.

## Example

    tableau-cli axis marks-to-front '{"field":"[<ds>].[sum:Sales:qk]","axis":"rows"}' --sheet "Dual-axis sales"

Verified on a local workbook copy: the SVG draw order changed, the shelf expressions and pane axis assignments
stayed the same, and a fresh Tableau process reopened the saved workbook with the changed draw order.
