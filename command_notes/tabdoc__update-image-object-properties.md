# tabdoc:update-image-object-properties

## Use
Properties of an Image object (`tabdoc:add-dashboard-object` with `object.image`): picture file, fit, centering,
alt text.

## Arguments that worked
- `dashboard`, `zone-id`, `is-scaled` (Fit Image), `is-centered`, `is-external-url` false (required although the
  catalogue lists it optional), `file-path` (a local PNG), `alt-text`. Result: the bitmap zone gets
  `param="<file path>"`, `alt-text`, `is-scaled="1"`; `is-centered` true is the default and is not written.
- `use-alt-text-as-tool-tip`, `image-url` (external URL, with `is-external-url` true) are optional.

## Preconditions
- `--show <dashboard>`; the zone must be an image zone.

## Traps
- The stored path is the given path, not an embedded copy (the packaged workbook embeds it on save).

## Example
    run tabdoc:update-image-object-properties '{"dashboard":"Dash","zone-id":12,"is-scaled":true,"is-centered":true,"is-external-url":false,"file-path":"D:/img.png","alt-text":"logo"}' --show Dash
