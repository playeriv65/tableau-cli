# tabdoc:set-zone-is-fixed-size

## Use
Fixed size of a zone: `state` true writes `is-fixed="true"` and `fixed-size` (the current extent).

## Arguments that worked
- `dashboard`, `zone-id`, `state`: true | false; `zone-ids` for several.
- `tabdoc:set-zone-custom-friendly-name {dashboard, zone-id, zone-friendly-name}` writes `friendly-name`.

## Preconditions
- The zone exists.

## Traps
- `fixed-size` is the extent at that moment; set the size with move-and-resize-zones first.

## Example
    run tabdoc:set-zone-is-fixed-size '{"dashboard":"Dashboard 1","zone-id":7,"state":true}'
