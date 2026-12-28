# Fresh read

Each round of a build fixes its own faults. To find the cause they share, workshop starts a fresh read. The Principal then picks what to do.

## When it reads

Workshop keeps a count of send-backs on each run. Each step or check that sends work back adds one. Two reviewers in one send-back count as one.

At a count of three, the step the work went to waits. A new agent starts to read. A delivery with a plan gets one read in its life.

- Findings you send to `build` from a round limit count too, by `send-to` or `rethink`.
- Your no and your own note don't count. Nor does a stop at a round limit.
- The count never goes down. `--restart` starts a new run at zero.
- A reply, CI fix or conflict fix gets no read. Nor does a review or a sweep.

## What it reads

The reader gets the work item, plan, diff, answers and notes. It also gets each report of a step that found faults, sent back or not. Workshop lists for it each report that is lost or won't open.

For a lost report, workshop gives the file name it last had in the run folder. Any step can rename a report. Workshop notes the file names each time the run changes.

It can change nothing. It runs with no pane, in a checkout of its own. It takes the model, effort and time limit of `ai-review`.

Its report is `fresh-read.md` in the run folder, and `workshop explain` gives the path. The report ends with one line of advice: go on, change the design or drop. The cost of a read that answers counts to the budget.

Workshop leaves out each line that quotes a hidden test. A long quote can make it leave out the whole report.

## The stop

The run stops with the code `fresh-read`. It is no failure, and it waits on the Principal. Workshop sends you nothing about it.

The work item stays where it is. `workshop wait` wakes the Principal with the advice and the path.

| To | Command |
|---|---|
| Go on with the step the work went to | `workshop retry <repo>/<key>` |
| Plan it again | `workshop send-to <repo>/<key> tasks "<what to change>"` |
| Drop it | `workshop drop <repo>/<key>` |

To go on keeps the rounds used. A new plan starts the rounds afresh.

The Principal needs your answer before it can drop the run. It asks with `workshop ask` and names the run on `Holds up:`. You can drop the run as ever.

No rule of the tick and no Operator touches this stop.

## A failed read

A reader can fail, hit the usage limit or run too long. Its answer can also lack the advice line. The run stops all the same and says why.

Workshop keeps any answer. It starts no second reader.

A drop, a restart or a move by hand stops a reader at work. A hold leaves the answer waiting until the run goes on.

The log has `fresh_read_started`, `fresh_read_ended` and `fresh_read_chosen`.
