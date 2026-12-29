# A trial of a lighter first-use hook

The [first-use hook](first_use.md) stops the first use of each acting command. The Principal then sends the call again. This trial tests a lighter hook against it.

[Run an experiment](../../../../docs/how-to/run-an-experiment.md#the-lighter-first-use-hook) says how to turn it on and read it.

## The two versions

`today` is the hook with the trial off. `lighter` lets a first use run and adds the same help text to the result. The state of the run comes with it, as it was before the call.

`lighter` makes no permission decision. Each later check still runs on the call.

## What runs and what stops in `lighter`

These run, as the `Undo:` line of each says how to undo or correct it:

`ask`, `claim`, `decisions`, `fix-ci`, `fix-conflict`, `focus`, `follow-up`, `follow-ups`, `hold`, `keep`, `merge-after`, `merge-cancel`, `note`, `page`, `pr`, `prepare`, `queue`, `rate`, `reconcile`, `reply`, `review`, `schedule`, `start`, `sweep`, `talk` and `workstream`.

Each other command stops, such as `merge` and `approve`. A new command stops too, until someone adds it to `TAKEN_BACK` in `first_use.py`.

A command whose `Undo:` line opens with "None" always stops, such as `retry`. A next step later in the line changes nothing. These also stop:

- `start --restart` and `decisions no`.
- `reconcile skip` and `follow-ups skip`.
- A `start`, `decisions`, `reconcile` or `follow-ups` with a word that the shell or `xargs` fills in.
- A call the hook can't read for sure, such as one with an open quote.
- A call whose added context passes 10,000 characters. Claude Code allows no more.

One call can hold a command that runs and one that stops. The hook stops that call once, with both texts. `start --restart` passes after a plain `start` has had its text, as uses count by name.

## Turns

A stretch is the part of a chat between two summaries. A summary, a `/clear` or a new chat starts one. A resumed chat goes on with the same one.

A new stretch takes the version that follows the last logged one. So a stretch that logs nothing gives its turn to the next. With [the shorter start](short_start.md#turns) on, the turn moves on at each summary, logged or not.

A second chat ends the stretch of the first. The first chat keeps its version and logs nothing more. An `Agent` helper gets the version of the stretch it works in.

Turning the trial on changes nothing until the next summary or new chat. Turning it off brings `today` back at the next call. The open stretch then logs nothing. With the shorter start on, that holds for a `lighter` stretch alone.

[The shorter start](short_start.md) is a second factor. With both on, each pair of versions gets the same share. The `version` field then names both, such as `lighter+shorter`.

## The event for a stretch

The end of a stretch logs one `principal_stretch` event, with no text of the chat. Run `workshop events` to see what its fields count. The figures are for the Principal chat alone, without its helpers.

A stretch logs nothing where the model never replied, or where the transcript fails to open.

The `refused` field goes by the words of each result. A hook can deny a call with no exit code. Such a call counts where the reason of the hook starts `Refused: `.

The file `first-use-trial.json` in the state folder holds the version of each chat.

## In `workshop stats`

`workshop stats` sets `today` and `lighter` side by side, by the first word of `version`. It gives the number of stretches and the median of each figure.

It also gives the median of calls for each 10,000 tokens a stretch grew. A stretch that didn't grow is left out of this figure.

`first_use_trial` in `--json` uses the field names of the event, plus `stretches` and `calls_per_10k`. The field appears once a stretch is logged.
