Prefer: tableau-cli field add or tableau-cli field move  (it builds the arguments for you; `tableau-cli field add --help` shows its body)

# tabdoc:drop-on-shelf

## Use
A field dragged onto Rows, Columns or a Marks card button, or a pill dragged from one shelf slot to another.
The catalogue has no entry for it: `run` sends it by registry id. Prefer `tableau-cli field add` and
`tableau-cli field move`; they build these parameters and check Tableau's offers first.

## Arguments that worked
- `visual-id-pres-model`: `{"worksheet": "<sheet>"}`
- `drag-source`: `drag-drop-schema` (from the Data pane) or `drag-drop-shelf` (from a shelf)
- `drop-target`: `drag-drop-shelf`
- `field-encodings`: `[{"fn": "[<ds>].[avg:Sales:qk]", "encodingTypePresModel": {"encodingType": "invalid-encoding"}}]`
  (`encodingType` is the Marks card encoding the pill comes from, else `invalid-encoding`)
- `shelf-drag-source-position` and `shelf-drop-target-position`, each a ShelfDropPosition:
  `{"shelfType": "rows-shelf|columns-shelf|encoding-shelf|none-shelf", "shelfPosIndex": N,
  "encodingTypePresModel": {"encodingType": "..."}, "isOverride": false, "paneSpec": N}`.
  From the Data pane the source is `none-shelf`, index 0, `invalid-encoding`.
- A Marks card button is `encoding-shelf` with `isOverride: true`, the encoding (`color-encoding`,
  `size-encoding`, `text-encoding`, `level-of-detail-encoding`, `tooltip-encoding`, `shape-encoding`,
  `sort-encoding` = Path, `wedge-size-encoding` = Angle, `geometry-encoding`) and `paneSpec` = the pane id
  (0 = the All pane). `shelfPosIndex` counts the pills of that card.
- `drag-description` `""`, `is-dead-drop` false, `shelf-drop-context` `none`, `is-copy` false,
  `is-right-drag` true when the field offers instances to choose from (see Preconditions).
- For a pill dragged from a shelf also `shelf-selection: [<shelfItemId>]` (ids from get-shelves).

## Preconditions
- The field instance must exist before the drop, else "The field ... does not exist in your database".
  `tabdoc:get-drop-field-aggregations {fn, shelf-type}` lists the instances Tableau offers (SUM, AVG, MEDIAN,
  YEAR, ...); drop one of those with `is-right-drag: true`. Measure Names and generated Latitude/Longitude
  list none: drop them as they are with `is-right-drag: false`.
- Works on an inactive worksheet.

## Traps
- A continuous pill dropped or moved among discrete ones lands after them.
- An encoding the mark type lacks becomes Detail (Shape on Bar); Size on a Text mark becomes Detail when the
  type changes. A geographic dimension on Detail adds generated Latitude/Longitude to Rows/Columns.
- Moving a pill: the target `shelfPosIndex` is the drop slot before the pill leaves its old slot.
- Wrong or missing parameters fail late in Tableau (a dialog or a hang); copy the shape from the grouped command.

## Example
Add the average of Sales last on Rows; the grouped command does the instance lookup and builds the drag:

    tableau-cli field add '{"field":"[<ds>].[avg:Sales:qk]","shelf":"rows"}' --sheet "Sheet 1"

## Drop a measure on an existing axis: Measure Values (CIS 40, batch n2)
Sheet: Rep on Rows, SUM(Total) on Columns. Drag SUM(Units) from the Data pane onto that axis: `drop-on-shelf` with
`shelf-drop-target-position` `{"shelfType":"columns-shelf","shelfPosIndex":0,"shelfDropAction":"combine",
"isOverlay":false,"isFolded":false,"encodingTypePresModel":{"encodingType":"invalid-encoding"},"isOverride":false}`
(the other keys as above, `shelf-drop-context` `quantitative`, `is-right-drag` true, source `none-shelf`). Tableau
makes the shared axis itself: Columns `Multiple Values` (Measure Values), Rows `Rep / Measure Names`, a Measure
Names filter on both measures. Verified (render and XML). The `shelfDropAction` values are
replace, combine, insert, swap, replace-all.

## Dual-axis shelf order
On a dual axis with the default draw order, the marks of the secondary axis draw in front. Reordering the
shelf pills changes which measure is on each axis. To control layer order with the existing axis assignments,
use [`axis marks-to-front`](tabdoc__reorder-folded-axes.md).
