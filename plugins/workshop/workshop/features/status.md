# What workshop status prints

`workshop status` lists every run and each work item that did not start. It changes nothing.

A finished talk labelled `queued` stays listed until you run `workshop drop prep-<key>`. That drop writes nothing to the work item and keeps the files of the run. A queued work item stays in the queue, and the drop tells you.

The first word of a line says what it is about:

| Line | What it holds |
|---|---|
| The label of a run, such as `fix` or `decide` | The run and its step. Then why it stopped or waits, or its PR. A run that [waits for data](../../../../docs/reference/board.md#what-waits-but-not-for-you) says what it waits for, how far it is and when the next look is |
| `held` | A run that waits on the files of another, and for how long. On `new work items`, why none start |
| `unmerged` | A finished run whose PR the tick won't merge, and why |
| `kept` | A run that kept its worktree or branch, and why. Or a [test copy](leftovers.md#what-keeps-a-test-copy) that stays |
| `unpushed` | A reply or conflict run with commits not pushed. It gives the count, or says it can't count them |
| `suite` | What runs in the line for [full test suites](../../../../docs/reference/commands.md#this-machine) |
| `waits` | A `qa` step that waits in that line |
| `skipped` | A work item that didn't start, and why. A queued one that [waits on a blocker](queue_order.md#the-text-of-a-wait) is listed too |

Three more lines count what waits for you. They are for proposed standing decisions, notes for siblings and follow-up work items. Each gives the command that lists them.

A `needs you` line counts the [decisions](asks.md) you settle. A `with the Principal` line counts those of the Principal. Where workshop can't read the list of decisions, one `counts` line says that instead. It gives the file or command to check, and no number. You get that line for one broken row in `asks.json` too. The same goes where `asks.json` is a symlink to a missing file.

## JSON output

`workshop status --json` prints one object, for scripts:

- `runs`: each run, with [the fields of a run](../../../../docs/reference/commands.md#json-output).
- `needs_you` and `with_principal`: the two counts, or `null` where the list can't be read.
- `held`: why no new work item starts, or empty.
- `skipped`: work item to the reason.
- `kept`: run to a line of text. The line starts with the path of the worktree. With no worktree, it starts with the branch.
- `unpushed`: run to a line of text.
- `suite`: the `command` that has the line for full test suites, its `folder`, `run` and `since`. It is empty where nothing has the line.
- `suite_waits`: each `qa` that waits in that line, with its `run` and `since`. `behind` is the run or folder that has the line, and `command` is what that one runs. Both are empty where nothing has it.
- `copies`: the folder of each [test copy](leftovers.md#test-copies) that stays, to the reason.
