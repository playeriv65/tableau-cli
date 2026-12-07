# tabdoc:move-point-annotation (also resize-point-annotation and move-point-annotation-target)

## Use
Move or resize an annotation as a drag does.

## Arguments that worked
Pass `visual-id-pres-model` `{"worksheet": S}`, not `worksheet`: `move-point-annotation` and
`resize-point-annotation` answer "missing: visual-id-pres-model" to the shorthand.
- `move-point-annotation`: `uid` (annotationId), `pt1` `{x,y}` drag start, `end-point` `{x,y}` drag end, `page-number` 0.
  The box (`<body x y>`) went from 130,-20 to 200,-100 for a drag of (570,480) to (770,380).
- `resize-point-annotation`: `uid`, `w` (new width in pixels), `is-right-drag` true, `page-number` 0:
  `text-width="180"` became `300` and the box offset moved.
- `move-point-annotation-target`: `uid`, `pt1`, `end-point`, `page-number`: moves the pointed-at spot
  (`targetPoint` 600,500 to 649,520).

## Preconditions
- The annotation exists; read `get-annotations` before and after (`areaRect`, `targetPoint`) and `read xml`.

## Traps
- For areas, use `sheet position-annotation` (see [update-area-annotation](tabdoc__update-area-annotation.md)).
  The separate `move-area-annotation-text` and `resize-area-annotation-text` calls were not verified.
- The drag commands are relative to the view pixels of the annotation's pane; check the result, do not trust it.

## Example
    run tabdoc:move-point-annotation {"visual-id-pres-model":{"worksheet":"Sheet 2"},"uid":1,"pt1":{"x":570,"y":480},"end-point":{"x":770,"y":380},"page-number":0}
    run tabdoc:resize-point-annotation {"visual-id-pres-model":{"worksheet":"Sheet 2"},"uid":1,"w":300,"is-right-drag":true,"page-number":0}

Verified live: XML `<body>` and `text-width` changed for a point annotation.
