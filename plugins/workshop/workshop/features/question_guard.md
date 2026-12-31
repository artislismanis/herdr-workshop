## The question guard

An open question dialog stops the Principal until you answer. Runs go on, but the Principal clears no stop and merges no PR.

A hook in the Principal runs `workshop question-guard` before each dialog. It refuses the dialog while a run is live. The refusal says to add the decision to [the list of open decisions](asks.md#a-question-from-the-principal) with `workshop ask <file>`.

A run is live while its state is `working`. A `held` or `finished` run doesn't count. With no live run, the dialog opens.

### One box opens while a run is live

A box for [a work item or a gate](without_me.md#queueing-on-your-click-in-the-principal-chat) opens at any time. So does a box for a [suggestion from a comment](other_comments.md), with the options `Add suggestion <n>` and `Leave suggestion <n>`. Each question in a box must be about one of those. The hook checks that the box holds [the short text](question_first.md#the-short-text) and its options, and nothing else. Where it doesn't, the refusal gives the right text.

The first line has the `<repo>/<key>` and a reference in brackets. After those come [the number of the decision](asks.md#when-a-number-changes) and its title. A work item that isn't on the list has no number. The reference changes with the stop and with any word of its card. A box with an old reference, number or title is refused. A box for the queue can add one `Changes:` line within the 60 words. The first line of the refusal says how many words are left for it.

The hook checks the rest of each question too:

- The `header` is `Go`, and you can pick one option alone.
- The options come in the order workshop gives. `Not now` can come last.
- An option has a label and a description, and no `preview`.
- Only the option workshop recommends can end in `(Recommended)`.

A gate box can have [two lines of its own](#the-pick-in-a-gate-box) too.

The list can hold [a question on whether to queue a work item](gate_pick.md#the-facts-in-the-question-on-the-queue). A box for that work item has the same text. If the title, size or risk has changed since, workshop reads the facts again for the box. The click is tied to those three alone.

[A go you type](typed_go.md) in the Principal chat needs no box.

The Principal waits while that box is open. Its rules say to open one only straight after your message, but nothing enforces that.

After a box, `workshop question-guard answered` saves the click. The Principal may not run it, or `workshop question-guard`. `[principal] allow` doesn't lift that.

At a gate, the box must hold [the background](#the-background-of-a-gate) and [the risk](#the-risk-at-a-gate) too.

The guard is on by default. To turn it off, set this in `config.toml`:

```toml
[principal]
block_questions = false
```

The checks on a box for a work item or a gate stay on.

### The pick in a gate box

Each question of a gate box says to type `Send back:` and then the change.

Where no option of a question shows `Recommendation:`, the session must add its own pick. The hook refuses the box without this last line:

```text
Claude's pick, not checked by workshop: <label>, as <reason>
```

The pick is advice alone. It changes no option, no command and no click. No option can end in `(Recommended)` beside it. Where an option shows a recommendation, the hook refuses a pick.

The hook also refuses the box where:

- The label isn't an option of that question or `Not now`.
- The reason is over 30 words, blank or still `<reason>`.
- The reason has a token, `(Recommended)` or a link: `://`, `www.` or `](`.
- The pick is split over two lines, or has a character that no screen draws.

### In your other sessions

The Principal has this hook in its own settings. [`install.sh`](../../../../docs/reference/install.md) adds it to `~/.claude/settings.json`, so your other sessions have it too. A live run refuses no box there.

The hook checks a box for a gate there and [saves your click](without_me.md#settling-a-gate-on-your-click). A question that names a gate first must hold the text workshop gives. Other boxes open as they are. In the agents of a run, in talks and in Leads the hook does nothing.

### The risk at a gate

The box gives the risk of the work item, and the click is tied to it. Workshop takes the highest from the labels, prepare and [the cell](../../../../docs/reference/pipelines.md#pipelines) of the run. Each work item of a PR needs a risk from a label or prepare.

The board and the list read no labels. They have the highest risk from prepare or the start of the run. The box can differ from them in two cases:

- The labels give another risk than the run began with.
- A label alone gives the risk, as on a PR that no run opened. The board and the list then have no line on it.

Where workshop can't work out the risk this way, the box has the same line as the list. That can be no line at all.

A sweep has no work item, so workshop reads no labels for it. Its box has the risk from the list. Without one there, the box has this line:

```text
Risk: none, as a sweep has no work item to rate.
```

### The background of a gate

Workshop writes these lines from the files in the folder of the run. They go into [the short text](question_first.md#the-short-text) of the box, the board and `workshop needs-you`. A long `What it does` line is cut or left out there. The card from `a` cuts each line after a few rows.

- `What it does` is the `What` line of the summary in `pr.md`. Where `pr.md` has no summary, workshop takes its first paragraph. Where `pr.md` has no text, it comes from `work-item.md`. Where neither file has text, the line is left out. A sweep proposal has no such line.
- `Release step` is one step to do by hand, at a `release` gate alone. The steps in `build.md` come first, then any that only `release.md` has. Each row of a table there is a step of its own. Workshop gives a heading a line of its own only where a step sits under it. A live check that passed is left out, unless `release.md` lists it. A step written right after or under that check stays.
- `Release steps` says why `build.md` gives no step, or gives the path of a file that can't be read. Steps can still be left to do.

Workshop leaves out a step of `release.md` that repeats one in `build.md`. A repeat has the same words under the same headings. A step with no heading in `release.md` needs the same words alone.

The headings must match in their words, whatever their level. A bare `#` doesn't count as one. Nor does `## More release steps`, which workshop writes.

A new step brings its headings with it, even ones listed before.

Each release step is there in full. Workshop hides each token. A private key with no end line hides the lines after it too, and a line then says so.

Workshop doesn't merge a PR by itself while an open decision names it. A name in the background doesn't count.

### An error lets the dialog through

The dialog opens in each of these cases:

- The guard can't read the config or a run file.
- The installed `workshop` lacks the command.
- The guard runs past its time limit.

No click is saved from such a box. The hook ends in `|| exit 1`, as Claude Code refuses the tool on exit code 2. `workshop` exits with 2 on a command it doesn't know.
