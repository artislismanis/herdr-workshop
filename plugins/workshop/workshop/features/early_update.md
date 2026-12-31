# Bringing the base in before a push

A repo can block a merge until the branch is up to date. Workshop then merges the newest base before a push that CI tests. If the base gets no new commit, one CI run is enough.

## Pushes that get the base

This is for a run that builds a work item. GitHub must ask for an up-to-date branch.

- The push at `open-pr`, on each round that pushes.
- The push at `ci`, where the run has something to push.
- On a PR out of draft, the base comes in before your go. Workshop adds nothing after your go.

GitHub asks with a rule in a ruleset, or by calling the open PR `BEHIND`. Classic protection hides its rule, so there `BEHIND` alone counts. The first push under classic protection has no PR yet, so it leaves the base out.

A [wait for a red base](red_base.md) is apart from this. Its green base comes in with or without the rule. [How it ends](red_base.md#how-it-ends) says when the reviews start again.

## Runs with no update

- A run on a PR that exists, such as a CI fix or a reply.
- A sweep.
- A PR in a stack, or a run on hold.
- A PR that a person opened before the first push, such as a draft of yours.
- A clash fix at `ci`, which has [its own rounds](../../../../docs/reference/pipelines.md#a-clash-at-ci).

A run saved by an older workshop has no note of who opened its PR. Workshop then treats that PR as its own.

A merge with a conflict is undone. The run pushes its own work, and `ci` handles the clash. A merge left open in the checkout stops `open-pr`, as it stops `ci`.

Where GitHub can't say what the rule is, workshop logs `check_failed`. It then pushes without the base.

The base can get a new commit after workshop reads it. Workshop then updates the branch when it merges the PR.

## What still holds

A pass of `ai-review` or `security` holds over a recorded merge of the base. A `safe` second check holds too. Any other new commit needs its own review and second check.

A later review round reads no line that came from the base alone. Where git can't add it to what a review saw, those lines count too.

Workshop checks that the merge holds nothing but its two sides. It then records it in `updates.json` and on the run. A merge of the base by a person or an agent doesn't count.

## In the event log

Workshop logs `updated_early` once for each such merge. `step` is `open-pr` or `ci`. `base` is the commit merged in, and `head` is the merge commit.

`merge_updated` means an update at the merge, which costs a second CI run.
