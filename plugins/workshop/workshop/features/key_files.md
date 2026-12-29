## Key files

A PR that changes a key file waits for you. Neither the tick nor the Principal merges it by itself. You can, with `M` on the board, `workshop merge <url>` or [`merge #12` typed in the Principal chat](typed_go.md#a-merge-you-type). `workshop merge-listed <key>` from you works too.

### What counts

- A file that [sets rules or changes checks](../../../../docs/reference/safety.md#safety), as in the handover. A `pyproject.toml` or `setup.cfg` counts where a check section changes, or it won't parse.
- A path or pattern in `key_files` in the table of the repo.

```toml
[repos.my-app]
key_files = ["install.sh", "bin/**"]
```

A pattern starts at the root of the repo. `*` stays in one folder and `**` crosses folders. Capitals don't matter. A pattern can't start with `/` or `./`, or end with `/`. It can't have `..`, `?`, `[` or `{`. Workshop stops on such a pattern and names it with its repo. `workshop doctor` prints what counts in each repo.

Workshop checks both names of a renamed file, and each deleted file. In a stack on GitHub, a key file in one layer holds every layer. The layers below it wait for you too. A PR also waits where workshop can't read all its files.

### What you see

The tick waits while a check or a needed review runs. Then [`workshop needs-you`](asks.md) lists the merge and names up to five of the files. It also gives any [other rule that stops the tick](merge_by_tick.md#what-waits-and-what-is-left-to-the-principal), such as a `Before the merge` release step. The tick leaves the PR a draft and doesn't update its branch. The next PR in line can merge.

A held draft has no merge entry in these cases. In a GitHub stack, one such layer is enough:

- Someone still asks for changes, or the second AI review does.
- A thread is open.
- An approval is missing, and `admin` in [`without_me`](without_me.md) doesn't skip it.
- It conflicts with its base, or is behind it in a stack.
- A check has failed.
- The `merge` list in `without_me` leaves out its size or risk.

A waiting merge of the tick or the Principal reads the files again. It does so right before the merge.

With `fix` and `merge` in `[operator] act`, your `M` [starts a conflict fix](without_me.md#a-conflict-fix-cancels-your-m-unless-the-table-allows-the-merge). That list must have the size and risk of the PR too. You haven't seen the new code, so press `M` again after the push.

### Dependabot

A version bump of a GitHub action is no key file change. All of these must hold:

- Dependabot opened the PR.
- Each commit has `dependabot[bot]` as its author, with a signature from GitHub that checks out. The one exception is [an update by workshop](#an-update-by-workshop).
- Each changed line is a `uses:` line, and the action before the `@` stays the same. The comment after the version can change. A line with a hidden line break fails this, as YAML reads two lines there.
- No file is new, renamed or gone.
- GitHub gives the diff of each file and lists each commit.

The tick still [leaves a Dependabot PR](merge_by_tick.md#what-waits-and-what-is-left-to-the-principal) to the Principal. This lifts no other rule for a merge.

#### An update by workshop

Workshop can bring a version bump up to date with its base before a merge. GitHub then adds a merge commit in your name. The PR still counts as a version bump where all of these hold:

- The first parent of the merge commit is a head that workshop has on record as updated.
- The second parent is a commit on the base branch.
- The merge commit has the same files as a clean merge of its two parents.

### The log

Workshop logs one [`key_files_held`](../../../../docs/reference/events.md) event for each held PR. It comes at the first hold, with the link and the files. Run this to count PRs by the week of that hold:

```bash
jq -rs 'map(select(.type == "key_files_held")) | group_by(.at | fromdate | strftime("%G-W%V")) | .[] | "\(.[0].at | fromdate | strftime("%G-W%V")) \(length)"' ~/.local/state/workshop/events.jsonl
```

This one gives the hours from that event to each merge. It covers PRs a run delivered:

```bash
jq -rs '(map(select(.type == "merged")) | INDEX("\(.repo)/\(.key)")) as $merged | .[] | select(.type == "key_files_held") | $merged["\(.repo)/\(.key)"] as $m | select($m.merged_at) | "\(.pr) \(($m.merged_at - (.at | fromdate)) / 3600 | floor)"' ~/.local/state/workshop/events.jsonl
```

For any other PR, take the merge time from GitHub.
