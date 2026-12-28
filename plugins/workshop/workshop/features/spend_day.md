## The spend of each day

Workshop logs what this machine spent on each past UTC day, as `spend_day` events. A chart over weeks can add up these events alone. They stay after Prometheus has dropped its data.

Each event is one mix of group, model family, rework and work item. `workshop events` lists the fields. The field `day` is the day of the spend, and `at` is the time of logging.

### The first tick after a day ends

A tick at least an hour past midnight UTC logs the day that ended. The first tick ever logs yesterday alone. Later ticks fill each day since then. They leave out a day that Claude Code has begun to clear.

A second tick or command adds nothing. After a kill, the next one logs the rest. A tick that can't open a transcript logs no day. It tries again in an hour.

The tick of a live check logs nothing, or the spend would count twice.

### Fill in past days

```bash
workshop fill-spend
```

It prints the first and last day it filled. It goes back to your oldest transcripts. Claude Code clears transcripts after `cleanupPeriodDays` in your Claude settings.

That is 30 days where you don't set it. The command leaves out a day that Claude Code has begun to clear.

### The groups

| Group | What it takes |
|---|---|
| `plan` | The steps that plan or prepare a work item |
| `build` | The steps that write the change and get its PR ready |
| `review` | The steps that check or follow up on it, and your talk about a draft |
| `principal` | The Principal and each Lead |
| `own sessions` | A session outside every run checkout, such as your own work or an eval |
| `other` | A step that no group lists, and spend in a run checkout between steps |

`GROUPS` in `spend_day.py` gives each step its group. A step of your own in a repo is `other`.

### Counting rules

- Each message in a transcript counts once, at the rates in `cost.py`.
- A model with no price is in the family `Other`, at the dearest rate.
- A one-shot call leaves no transcript. Workshop counts its `spent` event on the day of that event.
- `rework` is true after the work has gone back to an earlier step. A `round` above 0 in the `spent` event says it has.
- Where that event has no `round` field, the send-backs in the log decide.

### Gaps in the figures

- A machine with no workshop.
- Transcripts that are already deleted.
- Requests that no transcript holds, probably the permission checks of auto mode. The cost in the telemetry has them, so it is higher than the total here.
- One-shot calls that failed.
- Prices that differ from those of Claude Code.
- The one-shot calls of a live check, which runs a workshop of its own.
