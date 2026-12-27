## Late findings on the PR

A second AI review can find a fault once the PR is up. A reply run then fixes it. Workshop then puts each finding and its fix on the PR in one comment. The comment needs no go from you, but the push can.

The comment goes out on the first tick after the push. Workshop [pushes to a draft unasked, with some exceptions](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr). Any other push waits for your go. The comment starts with your `comment_prefix` and holds:

- Each finding in one sentence, notes too. The commit that fixed it follows, or the reason nothing changed.
- Each step passed with `override` in that run, and who passed it. The reason typed with it stays out.
- How the last test run went.

Each reply run gets its own comment, and no later run answers it.

## Who passed a step

The comment credits you with a pass that came in one of these ways:

- A key on the board.
- A terminal with no Claude session in it.
- A comment on the work item.
- An answer sent with `workshop decide`.

Any other pass goes down as one by the Principal, whichever Claude session sent it. In `passed_by`, the `overridden` event has `person` or `principal`. Its `by` field says [whose words are in the note](note.md#workshop-saves-who-sent-the-words).

## Text left out of the comment

A finding whose summary starts with `Security:` is one line. It says there was a security fault. The commit follows, or that there is no fix. The reviewer has to write that word. If a review forgets it, the fault goes in the comment.

A finding can hold what looks like a secret, a home folder path or an email address. The comment then gives its id and says workshop left the text out.

## When the reply run stops holding the merge

The reply run holds the merge until all of these are true:

- The comment is on the PR.
- Each finding has a fix, notes too.
- [`without_me.merge`](without_me.md) allows the size and risk, and `[operator] act` has `merge`.
- Nothing else [waits for your go](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr).

Otherwise the run waits for you. The tick still needs [a review of the new head](land.md#landing-from-the-tick) to merge it, at any risk.

## Which fixes count

The agent writes `late-findings.json` in the run folder. A fix counts where this run pushed its commit to the PR. An older or made-up commit counts as no fix. Where the file is missing or broken, the comment says it has no answer.

## A refused comment

Workshop saves the comment before it sends it. Each later tick looks for its hidden mark on the PR. It sends the comment again only if the mark isn't there.

After 10 failed tries workshop tells you, and the run stays with you. Press `prefix+shift+u` in its workspace and give your go. Workshop then tries the comment again. Your go also [pushes and posts what waits](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr).
