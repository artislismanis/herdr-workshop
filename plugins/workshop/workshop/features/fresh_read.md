# Fresh read

Each round of a build fixes its own faults. To find the cause they share, workshop starts a fresh read. The Principal then picks what to do.

## When it reads

Workshop keeps a count of send-backs on each run. Each step or check that sends work back adds one. Two reviewers in one send-back count as one.

Workshop counts a send-back as the step it went to starts. A later retry of that step adds nothing.

At a count of three, the step the work went to waits. A new agent starts to read. A delivery with a plan gets one read in its life.

- Findings you or the Principal send to `build` from a round limit count too, by `send-to` or `rethink`.
- Where a review stopped with `NEEDS_YOU`, a `send-to` with its findings to `build` counts as well.
- Your no and your own note don't count. Nor does a stop at a round limit.
- The [second check](second_check.md#not-safe) can stop at its limit, before its fix is built. The first retry then builds the fix and counts as one. If the branch clashes with the one below it, an agent fixes that first. The count then goes up as `build` starts.
- The count never goes down. `--restart` starts a new run at zero.
- A reply, CI fix or conflict fix gets no read. Nor does a review or a sweep.

[Changed hooks](../../../../docs/reference/safety.md) in `.claude/settings.json` stop the run before the reader starts. Restore the file and retry, or retry as it is to accept them. The read then starts.

## What it reads

The reader gets the work item, plan, diff, answers and notes. It also gets each report of a step that found faults, sent back or not. Workshop lists for it each report that is lost or won't open.

For a lost report, workshop gives the file name it last had in the run folder. Any step can rename a report. Workshop notes the file names each time the run changes.

It can change nothing. It runs with no pane, in a checkout of its own. It takes the model, effort and time limit of `ai-review`.

Its report is `fresh-read.md` in the run folder, and `workshop explain` gives the path. The report ends with one line of advice: go on, change the design or drop. The cost of a read that answers counts to the budget.

Workshop leaves out each line that quotes a hidden test. A long quote can make it leave out the whole report.

## The stop

The run stops with the code `fresh-read`. It is no failure, and it waits on the Principal.

While a Principal chat runs, the run doesn't count towards `max_waiting`. The board and `workshop needs-you` list it under [With the Principal](../../../../docs/reference/board.md#what-waits-but-not-for-you). You get one notice of the stop, unless [the Principal is at work](principal_wait.md#who-is-told-of-a-wait).

With no chat, [the stop is yours](asks.md#who-settles-each-one). You get a notice, and the run is under Needs you.

Each tick checks again whether a chat runs. If the chat closes after the stop, the run moves to Needs you. You then get the usual reminder.

The work item stays where it is. `workshop wait` wakes the Principal with the advice and the path.

| To | Command |
|---|---|
| Go on with the step the work went to | `workshop retry <repo>/<key>` |
| Plan it again | `workshop send-to <repo>/<key> tasks "<what to change>"` |
| Drop it | `workshop drop <repo>/<key>` |

To go on keeps the rounds used. A new plan starts the rounds afresh.

On the board, the option the reader advised is marked `(recommended)`. No option is marked where it advised a drop or gave no advice.

No rule of the tick and no Operator touches this stop.

## A drop by the Principal

You can drop the run as ever. The Principal needs your yes first, which it gets with `workshop ask`. Workshop takes the yes only where all of these hold:

- The question is exactly `Drop it?`, in any case.
- Its `Holds up:` line names this run and no other.
- Your whole answer is `Yes`, `Drop` or `Drop it`. The words of a picked option are your answer. They also count where their whole first sentence is `Drop it.`
- You gave it after the read ended.
- Nobody has asked or answered another question on this run since.

Any words can follow `Drop it.` in an option, as in `Drop it. The branch is lost.` The option `Drop it only if the tests fail` is no yes.

A [typed `yes`](asks.md#answering-by-number) picks the option the Principal recommends. A question asked after your yes ends it, even if the Principal takes that question back.

## A failed read

A reader can fail, hit the usage limit or run too long. Its answer can also lack the advice line. The run stops all the same and says why.

Workshop keeps any answer. It starts no second reader.

A drop, a restart or a move by hand stops a reader at work. A hold leaves the answer waiting until the run goes on.

The log has `fresh_read_started`, `fresh_read_ended` and `fresh_read_chosen`.
