Prefer: tableau-cli sheet annotate  (it builds the arguments for you; `tableau-cli sheet annotate --help` shows its body)

# tabdoc:set-annotation-rich-text-by-visual-id

## Use
Edits an annotation's text, with fonts and field references.

## Arguments that worked
- `worksheet`, `object-ids` `[0]` (the `annotationId` from `get-annotations`), `rich-text-content`: the rich text
  editor's HTML, the same as the worksheet caption: `<p><span style="font-weight: bold; color: #ff0000;
  font-size: 14pt">Top rep</span> sales</p>` stores `<run bold="true" fontcolor="#ff0000" fontsize="14">`.
- A field reference is the entity-escaped name: `<p>Sales &lt;Rep&gt; total &lt;SUM(Total)&gt;</p>` is stored as
  `<run><![CDATA[Sales <[ds].[none:Rep:nk]> total <[ds].[sum:Total:qk]>]]></run>` and renders the selected mark's
  values (`Sales Andrews total 438`).

## Preconditions
- The annotation exists (create-annotation). Returns `{}`.

## Traps
- Wrap the text in `<p>`: bare text next to a `<b>` tag was dropped (live, `tableau-cli sheet annotate`).
- A raw `<Rep>` is read as an HTML tag and Tableau shows "Unable to complete action". Write `&lt;Rep&gt;`.
- Format of the annotation box (shading, line, border) is not here: see tabdoc__set-sheet-style-enum.md with
  `elementAnnotation` (`saLineVisibility` off, `saBorderStyle` none via `set-sheet-style-enum`; `saFillColor` with
  `set-sheet-style-color` key `color` `#ffffff00`; `saHasFill` with `set-sheet-style-bool` key `bool` false). Stored as
  `<style-rule element="annotation"><format attr="line-visibility|border-style|fill-color|has-fill" .../>`.

## Example
    run tabdoc:set-annotation-rich-text-by-visual-id {"worksheet":"Sheet 2","object-ids":[0],"rich-text-content":"<p>Sales &lt;Rep&gt;</p>"}

Verified live: bold red run and field references in the XML and the render; the annotation shading none
and line none rules were stored and the render showed no box.
