# The start of a release step

A release step can start with words that say who does it and when.

| Start | When | Who |
|---|---|---|
| `Before the merge:` | Before the merge. The tick leaves the PR | Whoever merges it by hand |
| `By you:` | At the `release` gate, after the merge | You, with a click |
| `Measure:` | Once the data is in | The Principal, with a figure |
| None of these | At the `release` gate, after the merge | The Principal with proof at low or medium risk, else you |

Capitals don't matter in a start. It can follow a bullet, a number, a checkbox or bold marks.

A step under a `Before the merge` or `By you:` heading counts too. `Before the merge` with no colon still holds the merge.

## The Principal settles a gate

At low or medium risk, the Principal can settle a `release` gate. It can also settle the checks left after the merge. It runs `workshop prove <[repo/]key> "<proof>" ...`, with one proof for each step.

- Workshop writes each proof on the work item. It also writes it in the event log and [the decision log](audit.md).
- While a Principal chat runs, the board lists the gate under With the Principal. You get a notice unless [the Principal is at work](principal_wait.md#who-is-told-of-a-wait). With no chat, the gate is yours.
- You keep the gate at high risk or with no risk label. You keep it for a `By you:` step or an unreadable list. A lower label changes nothing for a run prepared or started at high risk.
- Workshop reads the risk and the steps again as the command runs. A stricter reading gives the gate back to you.
- The first answer holds, whether you or the Principal gave it.

## You also keep the gate in these cases

- The run is on [hold](hold.md). `workshop hold off <[repo/]key>` ends the hold.
- You said no at the gate. `workshop retry` opens it for you alone.
- You answered that the gate waits on data.
- The [live check](../../../../docs/how-to/deploy.md#deploy) of the run failed, ran over budget or did not start. You keep it too for one you [override or drop](#a-live-check-you-end-by-hand-has-not-passed).
- Someone off the `steers` list [edited the title or description after your yes](#an-edit-after-your-yes).

`Run.gate_no` in `store.py` decides who settles the gate. `workshop prove`, the board, `workshop status` and `workshop wait` ask it. Of these, `workshop prove` alone reads the risk and the steps again first.

## A live check you end by hand has not passed

A live check can stop with no verdict. You can end it with `workshop override <[repo/]key>` or `workshop drop <[repo/]key>`.

The next tick opens the `release` gate and says the check didn't pass. `release.md` lists the line of the check with your other steps. The gate waits for you at any risk.

To end the run as merged, remove all release steps. Take them out of the PR and the work item. The agent of the check can write `PASS` in `live-check.md` before it stops. That changes nothing.

## A gate keeps its strictest reading

Workshop reads the risk and the steps of a gate as the gate opens. It reads them again at each `workshop prove`. A label raised and then lowered between two reads isn't seen.

Some gates are yours as they open, as after a failed check or an edit. Workshop skips both reads for those.

The Principal can change a label or a list of steps after a gate opens. Neither change lets the Principal settle your gate.

The run keeps these in `gate_read`:

- The highest risk
- A missing risk label
- Any `By you:` step
- A risk or a list of steps workshop couldn't read

A later reading can add to these and never takes one away. Once one of them keeps the gate for you, only your click settles it.

## A drop in preprod keeps your steps by hand

Drop a run in preprod, and its checks and `Measure:` steps end. Your steps by hand still wait at the `release` gate in prod. A [live check](../../../../docs/how-to/deploy.md#deploy) among the steps still runs first.

A drop at the `release` gate itself ends the run.

## An edit after your yes

Someone off the `steers` list can edit the title or description after your yes. Workshop checks for that right after it reads the release steps. [Safety](../../../../docs/reference/safety.md#safety) says which edits and runs count.

Where it finds an edit, all the steps wait at the `release` gate for you. That holds whatever word they start with. No agent gets a `Measure:` step.

An edit can take out all the steps. The gate opens then too. It also opens where neither the PR nor the work item had a step. Check the history of the work item for steps the edit took out.

`release.md` says who made the edit. A new yes changes nothing at that gate. Read each step before you do it.

Sometimes workshop can't check for an edit. It then opens no gate and starts no live check or wait for data. The next tick tries again.

## Steps that wait for data

A step that starts `Measure:` reads a figure and changes nothing. Write it as `Measure: <what>. Aim: <the figure that passes>. Ready: <when>.`. A step that lacks `Aim:` or `Ready:` is a step by hand.

Once the PR is in prod, the run waits under [Waiting for data](../../../../docs/reference/board.md#what-waits-but-not-for-you). A fresh Sonnet agent checks if the data is in. It checks at once. It checks twice more, 6 hours apart. Then it checks daily. Its prompt tells it to run no command from a step.

When the data is in, `workshop wait` wakes the Principal. It runs `workshop figure <[repo/]key> "<figure>" met|missed ...`, with a pair for each step.

The run ends once the figures meet each aim. One missed aim stops it as `Follow-up after release`. Workshop never retries it by itself.

Run `workshop retry` to have the data checked again. Run `workshop override` to accept the miss and end the run as merged.

Steps by hand get their gate first. A [live check](../../../../docs/how-to/deploy.md#deploy) runs before both.
