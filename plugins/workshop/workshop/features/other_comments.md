# Comments from people who don't steer

Someone [off the `steers` list](../../../../docs/reference/safety.md#whose-comments-steer-a-build) can still post a good idea. A model with no tools sums up their comment on a work item. You then take the sum-up or leave it.

To have no model read these comments, set `other_comments = "ignore"` under `[repos.<name>]`.

## Each tick reads the new comments

This covers each build run on a GitHub or Jira work item. It goes on after the `build` step, until the run finishes or merges. The first read also takes comments posted before the run began.

Workshop puts each comment in a block with a new random mark. The comment can't know the mark, so it can't end the block.

A sum-up has three sentences and 35 words at most. A longer reply is a failed read. So is one that copies ten words in a row from the comment.

Workshop cleans a sum-up once, before it saves it. It takes out tokens and hidden characters. Then it cuts a text over 300 characters and ends it with `…`.

A comment that was read is not read again, even after an edit. Workshop reads ten comments an hour at most, over all repos. The rest wait, and so do all of them while usage limits hold new work.

## You get a notice when workshop gives up on a comment

Workshop tries a comment three times in all, then leaves it alone. It goes on to the other comments after each try. An outage of three ticks uses up all three tries. Workshop can then give up on several comments at once.

You get one notice for each such comment. It gives the writer, the link and what went wrong on the last try. That text is also in the log, under `check_failed`.

Follow the link and read the comment. If it holds a good idea, write your own [`workshop note`](note.md). The builder follows your note over a review finding.

The words of an error can repeat the comment. The notice and the log give only the type of the error, such as `ToolError`.

## Useful sum-ups wait on your list

`workshop needs-you` and the board show each useful sum-up. A comment with nothing to offer gets none. You see the work item, the writer, a link and the whole sum-up.

The question box gives the whole sum-up too. A yes adds that same text. A card too small for it takes no yes. It says where to read the sum-up instead.

Anyone can set their own name. Workshop takes links and symbols out of it, then cuts it at 40 characters.

No run and no merge waits for your answer. The sum-up leaves the list when the run ends. It comes back if you send the run back to `build`. `workshop stats` counts the sum-ups, the ones you took and the cost of the calls.

## Only your yes adds a sum-up

On the board, press `a` and pick `Add it` or `Leave it`. You can also run `workshop decide <number> yes`, or `no`, in your own terminal. A click in a question box counts too, in the chat you made it in. A no you type there later ends it.

Typing yes in a chat or a comment does nothing. Say a Claude session runs `decide` before you click. It adds nothing and says how to get a click.

A yes puts the sum-up in `work-item.md` under your name. It gives the writer of the comment too. The run also gets it [as a note](note.md), timed like any note of yours. The note rules out no review finding and accepts no risk.

A restart keeps each suggestion you took. Where you say no, the brief stays as it was.

## A stranger can still steer you

The sum-up comes from words a stranger wrote. The [safety page](../../../../docs/reference/safety.md#whose-comments-steer-a-build) says what cuts that risk. Read each sum-up before you take it.
