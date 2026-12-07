# tabdoc:hit-test-scene

## Use
Locate marks and labels in a rendered worksheet. `tableau-cli mark move-label` moves a label from a source point
to a destination point and verifies the same mark and pane after the gesture.

## Arguments that worked
- `worksheet` names the worksheet, and `pt1` is `{x, y}` in worksheet scene pixels. Leave `hit-test-flags` unset.
- `hit-test-style: label-test` returns `sceneModelDetailEnum: label-detail` and `sceneModelHitType: exact-hit`
  when the point is on a mark label. Use the returned `tupleId` to confirm the label's identity when moving it.
- `hit-test-style: exact-test` can confirm that a destination is on the corresponding slice of a pie chart.

## Preconditions
- The worksheet must have rendered. Use `read image` to inspect the label and `run --show <worksheet>` to query it.
- A label move uses the native worksheet window in a private session.
- A standalone worksheet with a select or hover action is refused before the gesture so the action cannot run.

## Traps
- Scene coordinates omit the worksheet title, shelves, sidebars and other window chrome. Verify the start with
  `label-test` before passing it to `mark move-label`.
- `mark move-label` checks that the destination contains the same mark's label after the gesture. An existing label
  from a different mark at the destination is refused before the drag.
- If the gesture fails verification, the command restores its Tableau undo position and checks the prior label positions.

## Example
    tableau-cli run --show 'Pie Chart' tabdoc:hit-test-scene '{"worksheet":"Pie Chart","pt1":{"x":477,"y":273},"hit-test-style":"label-test"}'
    tableau-cli mark move-label '{"from":{"x":477,"y":273},"to":{"x":379,"y":277},"tupleId":1}' --sheet 'Pie Chart'
