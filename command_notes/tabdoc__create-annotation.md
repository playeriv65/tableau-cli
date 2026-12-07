Prefer: tableau-cli sheet annotate  (it builds the arguments for you; `tableau-cli sheet annotate --help` shows its body)

# tabdoc:create-annotation

## Use
Annotate > Mark, Point or Area. The `tableau-cli sheet annotate` runs the steps below.

## Arguments that worked
- `worksheet`, `annotate-enum` (`mark` | `point` | `area`), `target-point` `{"x": 600, "y": 500}` in view pixels,
  `rich-text-content` (any text), and `selection-list` `[{"selectionType":"tuples","objectIds":[11]}]`.
- The tuple id comes from selecting a mark first: `tabdoc:select-by-value {"worksheet": S, "selection-update-type":
  "select-replace", "dimension-value-selection-models": [{"qualified-field-caption": "[Orders (Stationary Company
  Sales)].[Rep]", "select-values": ["Andrews"]}]}`, then `tabdoc:get-selection-info {"worksheet": S}`
  (`selectionList[].objectIds`).
- Read back: `tabdoc:get-annotations {"worksheet": S}` (`annotationId`, `annotateEnum`, `targetPoint`, `areaRect`,
  `annotationPlainText`) and `read xml` (`<annotations><annotation class="point|area" id=...>`).

## Preconditions
- The worksheet is shown (active); `run` does that for the sheet named in `worksheet` and restores the active sheet. The catalogue marks `selection-list` optional; Tableau answers "missing:
  selection-list" without it, even for a point or area annotation.

## Traps
- Box fill and border are the worksheet's annotation style (Format > Annotations), shared by all its annotations:
  `set-sheet-style-color` `saFillColor` / `saBorderColor`, `set-sheet-style-int` `saBorderWidth`,
  `set-sheet-style-enum` `saBorderStyle` on element `elementAnnotation`, written as `<style-rule
  element="annotation">` (`fill-color`, `border-color`, `border-width`, `border-style`). `tableau-cli sheet annotate`
  takes `fill`, `borderColor`, `borderWidth`, `borderStyle` and also clears the mark it selected (the selection dims
  the rest of the view in a render). Verified by render: cream box with a red 3 px border.
- `formatted-text` fails with an empty HTTP 500; use `rich-text-content`.
- `rich-text-content` here is stored literally (`<p>Top</p>` showed the tags). Set the real text afterwards with
  `set-annotation-rich-text-by-visual-id` (see its note).
- Without a selection every call fails with a "Go to Support 5A2418A2" dialog (the CLI reports it and goes on).
- Tableau moves `targetPoint` to the mark or the area it snaps to (asked 600,500 for a point, annotation stored there;
  an area asked at 900,400 came back at 558,350 with a 101 x 100 box).
- The id of the new annotation is the last of `get-annotations`.

## Example
    run tabdoc:create-annotation {"worksheet":"Sheet 2","annotate-enum":"point","target-point":{"x":600,"y":500},"rich-text-content":"x","selection-list":[{"selectionType":"tuples","objectIds":[11]}]}

Verified live: mark, point and area annotations created and rendered; no document import.
