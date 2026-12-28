---
type: Reference
title: The check of a failed hidden test that ran before
description: How the builder learns why a hidden test fails. What happens when it fails after an earlier proof ran it. Also when the run stops.
---

# The check of a failed hidden test that ran before

A hidden test can be wrong, and the builder can't read it. A done line is due for a check where its test fails after an earlier proof ran it. That earlier run can be a pass or a failure. `proof` checks the test first.

Where a test fails on the first proof that runs it, the work goes to `build`. A line you [passed by hand](../../../../docs/reference/pipelines.md#pipelines) gets no check.

A done line with new words or a new test starts afresh. You can have the tests written again, or change a done line. Workshop then clears its record of failures. It keeps the record of a pass where the words and the test stay the same.

The check is one model call with no tools, for all the lines due. It reads each done line, its test files and the end of its log. It gets no code of the build.

| Answer | What it means | What happens |
|---|---|---|
| `code` | The build doesn't meet the done line | The work goes to `build`, with the fault in `proof.md` |
| `test` | The test itself is wrong | The test writer writes it again, then `proof` runs |
| `test setup` | The test fails before it reaches its check | The same as `test` |
| `none` | The call failed, gave no clear answer or the test didn't fit | The work goes to `build` |

## The builder gets one sentence for each failed test

Each failed done line gets one sentence in `proof.md`, after the exit code. It says what was expected and what the build gave. This holds on a first failure too. The prompt of the next build has the same lines.

A `code` answer brings its own sentence. One more model call writes the sentences for the other failed lines. It gets each test and its log, cut where they are long. The two calls share the time limit of one check.

`proof.md` says "No safe reason can be given." in these cases:

- The sentence gives a test away
- The call failed or ran out of time
- The reply left the line out, or gave two sentences that differ

## The builder can dispute a test

A sentence can show that a test asks for more than its done line. The builder then leaves the code alone. It lists the line in its report under `## Disputed`, as `- Done line 3: why`.

If that test fails again, the check gets those words as a claim to weigh. They prove nothing. Only a `test` or `test setup` answer has the test written again.

## A rewrite costs the builder nothing

No build or `qa` runs before the next `proof`. A rewrite uses no round of `proof`. It isn't a send-back. It moves no rung on the [effort ladder](ladder.md).

The same proof can find other faults too. The builder gets those after the rewrite, and that send-back counts.

The test writer gets the done line, the answer and the reason. They are in `rewrite.md`, beside the tests. The writer reads the code as it was before the build. The other done lines keep their tests, byte for byte.

## One rewrite for each done line

Workshop writes the test of a done line again once in a run. A done line with the same words is the same line.
A second `test` or `test setup` answer for that line stops the run at `proof`. The Principal can then act on the stop, as on any failed step.

`workshop override` passes each done line that failed. `workshop send-to <key> acceptance-tests` writes the tests again. You asked for that rewrite, so workshop doesn't count it.

The writer you send for gets `rewrite.md` too. It says which tests the check found wrong.

## A stopped rewrite keeps the last tests

A writer can stop before it hands a rewrite back. You can pass that stop or send the work on.

The next `proof` runs the tests from before the rewrite. The wrong test is one of them, so the run can stop again.

## Reasons that quote a test

A model can quote a test or its log in a reason or a sentence. It can name a path, an id or a word of one. Workshop leaves such text out.

Workshop leaves out text with one of these names, of two letters or more:

- A test file, with or without its ending
- A function, class or titled test in a test file

It also leaves out one word of a longer id, at 8 characters or more. A folder name can stay. So can a word from the work item or the plan, as the builder reads those.

A helper in the tests can have a common name, such as `build`. Workshop then holds back each sentence with that word.

Where a `reason` from the test writer quotes or names a test, `proof` drops that `reason`. `proof.md` and `evidence.md` list its done line alone.

In a rewrite, the writer can give a done line a `reason` in place of a test. That `reason` must not quote or name a test. Nor may it repeat what the check said. Workshop tells the writer once of a `reason` that does. If it still does, the run stops.

## What gets counted

`hidden_checked` holds the number of the done line and the answer. `workshop stats` counts the answers.

`hidden_reasons` counts the lines of a proof that got a sentence and those that didn't. It leaves out a line whose test is written again. No event holds a sentence.
