# Steering a run at work

`workshop note <[repo/]key> "<text>"` gives a run your guidance while it works. A plain note leaves the run at its step. The note is unread until a builder gets it or [an `override` or `send-to` closes it](#a-pass-by-hand-can-close-a-note).

- A build agent at work hears the note at once.
- A `tasks` agent hears it at once too. The builder still reads it later.
- At any other step, the note waits for the next build prompt.
- The next `ai-review` and `security` prompts hold each note given to the run, closed ones too. A review that passed before the builder read the note runs again.
- The reviews can pass with a note still unread. The run then goes back to the builder, which uses up no round.

Where your note and the findings of a review differ, the builder follows yours. The text goes to the agents and to `answers.md` in the [records folder](../../../../docs/reference/run-files.md#records) of the run. It never goes on the work item or in `events.jsonl`.

`workshop status` marks a run whose note still waits for a builder. In `--json` the mark is `unread_note`. `workshop start --restart` keeps an unread note with its mark, and drops a closed one.

## A pass by hand can close a note

An `override` or `send-to` passes a step by hand. Where it leaves a run past its last build step, it closes unread notes. An older note then can't undo your command. No builder gets a closed note.

- Your command closes any note. That covers picks of the Principal and suggestions you took.
- A command of the Principal closes only the notes it left. Yours still sends the run back.
- The command prints the text of each note it closed. A command from the board leaves the text up until you press a key. A command sent as a work item comment prints nothing. Read the note in `answers.md`, or a suggestion you took in `work-item.md`.
- Nothing closes while review findings still have to go back to the builder.
- An `override` on a wait for shared files closes nothing. Nor does one at a budget stop, unless the step failed.

To open a closed note again, leave it with `workshop note`. The `notes_closed` event holds the count and the sender, never the text.

## The Principal leaves notes too

The [Principal](../../../../docs/reference/operator.md#talk-to-the-principal) leaves a note for a run that loses [a clash of two plans](plan_clash.md). Each prompt with that note says no person decided it, and so does `answers.md`. The builder follows it, but it rules out no review finding. Its `note_left` event has `by` as `pick`.

## A suggestion you take is a note

A yes to a [suggestion from a comment](other_comments.md#only-your-yes-adds-a-sum-up) leaves a note too. Each prompt with that note says a model summed up a comment and you took it. It goes in no `answers.md` and logs no `note_left` event.

## Text the Principal sends on its own

Workshop marks the text of six commands run from the tab of the Principal. They are `note`, `override`, `answer`, `retry`, `rethink` and `send-to`. In `answers.md` and `feedback.md` that text starts with this line:

> This is from the Principal, an agent. No person said it. It settles no review finding and accepts no risk.

- Prompts repeat that no person said it. Where the text clashes with a review finding, the agent follows the finding. The answer of a person also comes first.
- Workshop also writes down an `override` with no note. That keeps the PR text from saying a person passed the step. Where a passed line fails again, the proof report says the Principal passed it.
- A `workshop note` of this kind has its own heading in prompts. Its `note_left` event has `by` as `principal`.
- Text from `decide`, the board or a terminal is the word of the person. A click of the person on a gate counts as their word too. Text the Principal passes on for them with one of the six commands does not.
- A Claude session that workshop can't read counts as the Principal.

## Workshop saves who sent the words

Workshop saves the sender next to the words, as `by`. The value is `person` or `principal`. In `answers.jsonl` it saves [how the words came in](audit.md#who-gave-the-answer) too, as `source`. Words with `session` are never taken as yours. It is in `answers.jsonl` and the events `answered`, `retried`, `overridden` and `budget`. A `sent_to` event keeps it in `who`, and says in `by` how it was sent. An old `rejected` keeps it in `by`. Where an event has no sender, workshop names no person. It says `was sent back`, for example.

- The function `_take_back` alone sets `sender_who` on the run and `who` on `sent_to`. A check or workshop itself leaves the sender empty. That way no old sender stays.
- The files `answers.md` and `feedback.md` have no such field, and nor do comments. There [the line of the Principal](#text-the-principal-sends-on-its-own) marks its words.
- The Operator never proposes a standing decision from words of the Principal.
- The `learn` sweep cuts denied commands from words unless `by` is `person`. In `feedback.md` it starts at the first line of the Principal.

Code that reads these words takes the label from `said.py`. `test_saved_words.py` runs each reader with a person, the Principal and no sender.

## `--stop` ends the step

Use a plain note where the agent can take it and carry on. Use `--stop` where the work in hand is wrong or wasted.

`--stop` ends the agent or command at work, and the run stops for you. Edits with no commit stay in the worktree. `proof` can swap in old files for a test. Workshop first puts the new ones back. The reason for the stop then has each done line that a pass would waive.

Workshop treats this as a stop you made. It starts no agent and retries nothing. Carry on with `workshop retry`, at any step. The next build prompt holds the note.

## `--stop` ends a check or a review

`--stop` also ends a running [second check](second_check.md) or second AI review. No verdict is recorded and nothing goes on the work item or PR. No agent gets your text. Of your words, a check gets only [your answers to the run it checks](second_check.md#the-answers-a-check-reads).

`workshop retry` starts it again and `workshop drop` ends it. A dropped check starts none on that commit, but a new commit gets one. A dropped review gets no new one. A merge that waited for a check or review still waits for you.

Workshop refuses a plain note to a check or review.

## A note that ends an agent can stop the run for spend

Workshop checks the spend of the run when a note ends the agent at work. The [stop for spend](../../../../docs/reference/cost-and-trust.md#cost) then applies, even with no `--stop`. The reason for the stop starts with the spend. These notes end an agent:

- A note with `--stop`.
- A changed done line, at or past `acceptance-tests`.
- A plain note while workshop tests a finding of a review.
- A plain note while a builder looks for the cause of a failed fix.

## A changed done line gets new tests first

With a plan in place, say whether the note changes one of its done lines. A call that leaves this out prints the lines and exits with an error. It changes nothing.

- `--no-done-line`: the note changes none of them.
- `--done-line <n> "<new line>"`: the note changes this one. Workshop saves the new line in `tasks.md` and leaves the others as they were. Leave one note for each line you change.

A changed line sends a run at or past `acceptance-tests` back there. Workshop first ends the agent or command at work. The build starts once that step passes. Any other run gets the line like a plain note.

## A note starts no stopped run

Workshop keeps the note and doesn't set the run going. `--stop` adds nothing. A changed done line can move the run to `acceptance-tests`. It waits for you there. The reason it stopped stays first on the card. That reason can warn of changed hooks or a secret. A question from the AI review comes off the card once the run moves.

## A note cut short can leave the run stopped

This is for `--stop`, and for a changed done line at or past `acceptance-tests`. Workshop first saves the run as stopped and keeps the note. A kill after that save leaves it stopped. After a changed done line, leave the note again before you retry. The build would otherwise use the old hidden tests.

## Refused notes

- A run that has finished, or one with no build step. `--stop` still works on a running check or review.
- A note that names a hidden test, as the builder must not see it.
- A call from the agent of a run or the Lead of a workstream.
- A changed done line from a Claude session that takes a run off [its gate](without_me.md#settling-a-gate-on-your-click). Leave that note from your own terminal, or settle the gate first.
- Any note from the Principal at a stop for [files a read-only step changed](../../../../docs/reference/operator.md#changes-left-by-a-read-only-step). Only the person clears that stop.
