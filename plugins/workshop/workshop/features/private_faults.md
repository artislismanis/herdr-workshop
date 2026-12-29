# The private list of old security faults

In a public repo, a work item for an old security fault gives it away. Workshop puts the fault on a private list on this machine. The change then carries on. [The check of pre-existing findings](pre_existing.md) says which findings get there.

## The entries

The list is `private-faults.json` in the state folder, outside `runs/`. Its file mode lets only your user read it. You keep it when you drop, restart or tidy a run.

An entry has the finding, its place, its test and the files of that test. It also has the repo, the run, the reviewer and the time in UTC.

A fault found again adds no entry. Workshop looks for the same summary and place first. Then a model compares it with the entries of that repo on the same file. With no clear answer, workshop adds an entry.

## List the faults and close one

`workshop private-faults` prints the open entries. `workshop private-faults close <number> "<reason>"` closes one and keeps your reason. Nothing else closes an entry, even a change that fixes the fault.

A review that finds a closed fault again opens its entry. The entry keeps the old reason.

You and the Principal can run the command. Workshop refuses it to a run agent. The agent can't `Read` the list, or name its file in a Bash command.

## JSON output

`workshop private-faults --json` prints every entry, closed ones too:

| Field | What it holds |
|---|---|
| `number` | The number `close` takes |
| `state` | `open` or `closed` |
| `reason` | Why it was last closed, else empty |
| `repo`, `step` | The repo, and the reviewer that first found it |
| `run`, `at` | The run and UTC time that last opened it, as in `2026-12-28T09:30:00Z` |
| `summary`, `place`, `text` | The finding |
| `test`, `files` | The test, and the text of each of its files |

## A new entry wakes the Principal

The line of [`workshop wait`](principal_wait.md#what-wakes-the-principal-or-a-lead) gives the repo and the run. It counts the open entries of that run. It has no word of the fault. An entry that opens again wakes the Principal too. A Lead gets no line.

The log gets a `private_fault` event with the number and that count.

## What workshop keeps out of the report

Workshop takes the finding out of the report of the review. All line notes of that reviewer go too. So do the saved test of the finding and the output of its runs.

Free text can hint at the fault, and workshop can't check it for that. The `## Handover` and all other free text of that reviewer go as well. This holds for the rest of the run.

These parts stay:

- The other findings
- `## Addressed`, for the findings workshop knows
- The decision
- The risk
- The verdict

What workshop posts doesn't say that there is an entry. A question from that reviewer goes on the work item without its words. You read it on the board.

## A review that ends with no check

You can pass or drop a run before workshop checks its report. A review can also stop halfway. Workshop then saves each old security fault in the report with no check. It clears the report the same way.

If it can't save one, it moves the report to a file that ends in `.unsaved`. No later step reads that file.

## A list workshop can't read

The file can be cut short or be in the wrong form. Workshop then leaves it as it is. The finding becomes `blocking`. The command gives the path and what is wrong.

Mend the file by hand. You can also move it away, and workshop starts a new list.

## What gets past

- The text of another finding can hint at the fault. The builder needs that text, so it stays.
- A script an agent runs can read the list.
- A report whose findings workshop can't read keeps its text.
- `ai-review` can leave `Security:` off a finding. Workshop then treats it as any other old fault. A public work item can hold it.
- A deleted line leaves nothing to blame. A fault from one can pass as old.
- Workshop can't always learn if a repo is public. It then treats it as public. An old security fault of a private repo goes on the list and gets no work item.
- Other files in the folder of the run keep the finding. Examples are `checked.json` and the files of the [reviewer panel](panel.md).
