# tabdoc:synchronize-axis (unsupported; use set-axis-fold-state)

## Use
Synchronize Axis is done by `tabdoc:set-axis-fold-state` with `synchronized`:
see tabdoc__set-axis-fold-state.md.

## Arguments that worked
None. The command needs a selected axis (`selector` or `selection`). Tried on a dual axis: `selection` of type
`nodes` (node, selectedNodes), `oriented-nodes`, and after `select-axis-tuples`: all return `{}` and change nothing;
`shelf-fields` with object ids fails with error 00BF554A.

## Preconditions
A dual axis.

## Traps
Node selections have no native command (HANDOFF, Saved selection), so the axis cannot be selected through commands.

## Example
    run tabdoc:set-axis-fold-state {"worksheet":"S","fn":"[ds].[min:Total:qk]","axis-orientation":"o-vert","duplicate-index":0,"axis-fold-state":"synchronized"}
