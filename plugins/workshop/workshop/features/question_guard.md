## The question guard

An open question dialog stops the Principal until you answer. Runs go on, but the Principal clears no stop and merges no PR.

A hook in the Principal runs `workshop question-guard` before each dialog. It refuses the dialog while a run is live. The refusal says to add the decision to [the list of open decisions](asks.md#a-question-from-the-principal) with `workshop ask <file>`.

A run is live while its state is `working`. A `held` or `finished` run doesn't count. With no live run, the dialog opens.

### One box opens while a run is live

A box for [a work item or a gate](without_me.md#queueing-on-your-click-in-the-principal-chat) opens at any time. Each question in it must be about one of those. The hook checks that the box says what workshop reads. Where it doesn't, the refusal gives the right text.

The Principal waits while that box is open. Its rules say to open one only straight after your message, but nothing enforces that.

After a box, `workshop question-guard answered` saves the click. The Principal may not run it, or `workshop question-guard`. `[principal] allow` doesn't lift that.

At a gate, the box must hold [the background](#the-background-of-a-gate) too.

The guard is on by default. To turn it off, set this in `config.toml`:

```toml
[principal]
block_questions = false
```

The checks on a box for a work item or a gate stay on.

The Principal alone has this hook. The agents of a run keep their dialogs. So do talks, Leads and your own sessions.

### The background of a gate

Workshop writes these lines from the files in the folder of the run. The box, the board and `workshop needs-you --json` all get them. A card on the board cuts each line after a few rows. Where a box lacks one of these lines, the refusal gives every line.

- `What it does` is the `What` line of the summary in `pr.md`. Where `pr.md` has no summary, workshop takes its first paragraph. With no such file, it comes from `work-item.md`. A sweep proposal gives its `What:` line or its question.
- `Release step` is one step to do by hand, at a `release` gate alone. The steps in `build.md` come first, then any that only `release.md` has. Each row of a table there is a step of its own. Workshop gives a heading a line of its own only where a step sits under it. A live check that passed is left out, unless `release.md` lists it. A step written right after or under that check stays.
- `Release steps` says why `build.md` gives no step, or why `release.md` can't be read. Steps can still be left to do.
- `Picking option` says what a pick of that option does. A merge, a drop and a send back from the board get no line.

A line from a file is cut after 300 characters. It then says where to read the whole text. Text from `pr.md` or `build.md` gets the link to the PR, if there is one. Any other text gets the path of the file. Workshop hides each token. A private key with no end line hides the lines after it too, and a line then says so. Where a file can't be read, its line says `not known` and why.

Workshop doesn't merge a PR by itself while an open decision names it. A name in the background doesn't count.

### An error lets the dialog through

The dialog opens in each of these cases:

- The guard can't read the config or a run file.
- The installed `workshop` lacks the command.
- The guard runs past its time limit.

No click is saved from such a box. The hook ends in `|| exit 1`, as Claude Code refuses the tool on exit code 2. `workshop` exits with 2 on a command it doesn't know.
