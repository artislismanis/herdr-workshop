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
- The board lists the gate under With people, and you get no notice.
- You keep the gate at high risk or with no risk label. You keep it for a `By you:` step or an unreadable list. A lower label changes nothing for a run prepared or started at high risk.
- Workshop reads the risk again as the command runs. Where the risk has risen, the gate goes back to you.
- The first answer holds, whether you or the Principal gave it.

## Steps that wait for data

A step that starts `Measure:` reads a figure and changes nothing. Write it as `Measure: <what>. Aim: <the figure that passes>. Ready: <when>.`. A step that lacks `Aim:` or `Ready:` is a step by hand.

Once the PR is in prod, the run waits under [Waiting for data](../../../../docs/reference/board.md#what-waits-but-not-for-you). A fresh Sonnet agent checks if the data is in. It checks at once. It checks twice more, 6 hours apart. Then it checks daily.

When the data is in, `workshop wait` wakes the Principal. It runs `workshop figure <[repo/]key> "<figure>" met|missed ...`, with a pair for each step.

The run ends once the figures meet each aim. One missed aim stops it as `Follow-up after release`, and nothing retries it.

Steps by hand get their gate first. A [live check](../../../../docs/how-to/deploy.md#deploy) runs before both.
