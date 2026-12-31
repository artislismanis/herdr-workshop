---
type: Reference
title: "Safety"
description: "What workshop checks, what an agent is kept from, the token that can't act as you, and the limits."
tags: ["safety", "limits", "tokens"]
status: draft
---
## Safety

[Controls](../explanation/controls.md) lists each control, its default and its setting.

- A work item runs only if you were the last person to change it, because work item text steers the agent. Use `--over-cap`, or add the `<label>-override` label yourself, to run one anyway. A `command` source's items always count as someone else's until its entry sets `trusted = true`.
- Say someone off the [`steers` list](#whose-comments-steer-a-build) opened a work item. It waits for your yes before its first start. The reason names who opened it. To say yes, add the `<label>-override` label yourself or use `--over-cap`. A comment or an edit of yours is no yes. Nor is signing off a talk, as the text of the opener stays in the work item. A yes covers the title and description as they stood, to the second. If someone off the list changes either later, it needs a new yes. A label that is already on is no new yes, whoever added it. Take it off and add it again. A restart keeps the yes you gave with `--over-cap`.
- A build run can [read its work item again](run-files.md#run-files), as when you send it back to `tasks`. Runs on a PR, prepare runs and sweeps don't make this check. Nor does a second AI review. Say someone off the list changed the title or description since the run began. The run then keeps its old copy and waits for a new yes. This holds for a work item you opened too. Add the `<label>-override` label, taking it off first if it's on. Then give your command again. Or start the run again with `--restart --over-cap`. A `send-to` comment made before your yes does nothing. Workshop replies once with the reason. An edit by a bot counts here only where someone off the list opened the work item. An edit that waits for a yes starts no [live check](../how-to/deploy.md) after the merge either. The reason is in `release.md`. Such an edit also puts [each release step](../../plugins/workshop/workshop/features/release_steps.md#an-edit-after-your-yes) at a gate for you alone. Read each one before you do it. The gate opens even with no release steps listed.
- A work item waits while a work item blocking it is still open: GitHub's "blocked by" or Jira's "is blocked by". A blocker whose run has merged holds nothing back. On Jira a blocker counts as finished when it's Done, or in a status listed in `[jira] unblocked`.- In a repo whose table sets `stack = true`, a work item with one blocker starts once the PR for that blocker is open. It starts on top of the branch of that PR, and its own PR targets that branch, so its diff holds only its own change. `workshop start` stacks it the same way. With `--restart`, it moves the branch of the run onto that PR, but refuses where the branch holds commits of its own. Each tick moves it onto new commits below, and onto the base once the PR below merges, though not while another run, such as a CI fix, is working or stopped on its PR. A tick leaves the branch alone once an agent step starts. That lasts until the checks for secrets and [the diff rules](../../plugins/workshop/workshop/features/diff_rules.md) pass, or you say yes or pass. Above the bottom layer, workshop checks the commits of read-only steps for secrets too. A tick never moves a branch with an open PR that someone else pushed to. When a move is due, you get a stop. A finished run gets one notice instead. So does a run that waits on you, which keeps its card. Once you answer, a later tick tries the move again. The branch moves once you merge the pushed commits into the worktree. A newer push of theirs stops it again. A move also stops where the push would [lose their work](#work-of-others-on-a-branch), where the worktree is on another branch, or where [`gitleaks` finds a secret or fails](pipelines.md#gitleaks-reads-the-commits-before-each-push). A conflict goes to a fresh agent, and waits on you after three. `M` refuses a PR until the one below it has merged. A stack stops at five layers: the sixth work item waits for the bottom one to merge.
- Gates are answered only from this command line, so nothing in a work item can approve one.
- A blocked run takes guidance only from a comment you wrote, and nobody else edited. Comments of others on the [`steers` list](#whose-comments-steer-a-build) reach the agent as background, never as instructions. A comment of someone off the list never reaches it. Everything workshop posts starts with `comment_prefix`, `[ai]` by default, so it can't count as your comment.
- A repo with `watch = true` has workshop merge its base into your PRs and run its `qa` command with what came in, so code written by anyone who can push or merge to the base runs on your machine, with your access and nobody watching. It's set per repo, and off by default: see Keeping a PR green.
- Agents commit their own work, and workshop commits whatever a step leaves uncommitted before it pushes. Only workshop opens PRs, and only drafts. On a delivery an agent may push the run's branch with a plain push, except on a [clash at `ci`](pipelines.md#a-clash-at-ci). On a reply, CI fix or conflict fix it only commits, as workshop does the push, and on an open PR only on your go. A review and a read-only step commit nothing, and a read-only step that does stops the run. Nor does a step of your own in a prepare, sweep or after-merge run. Where the repo's commit checks refuse workshop's commit, their output goes back to `build` with `fix-commit.md`, twice at most. Workshop replaces a branch on GitHub only while it holds workshop's own push or a commit this worktree has been on. A commit you merged into the worktree counts too, even after a rebase. That holds once workshop has checked the worktree with the merge in it. Before each force push it also looks for [work of others the push would lose](#work-of-others-on-a-branch). On a PR it didn't open, it replaces only a `workshop/` branch.
- Files that look like secrets are `.env`, `.env.*` apart from `.example`, `.sample`, `.template` and `.dist`, `*.pem`, and `id_*` with no extension. Added lines look like secrets where they hold a token of a type in `SHAPES` in [`leaks.py`](../../plugins/workshop/workshop/leaks.py). That list has the password in a URL too, though not a plain placeholder such as `password`. A random-looking value set on a name such as `token` or `secret` counts as well. A `(` or `[` after such a value marks it as code. So does a plain dotted name, such as `self.tools.token`. Only added lines are read, not binary files. Workshop leaves new and changed secret files, and files with such a line, out of its commits, and the handover lists them, a line as `path:line` with the value never shown. A deletion is committed, and so is the base's own copy or line in a merge. In a merge, a file held for a line is committed as the base has it, with both sides' changes left on disk. A standing decision with such a line isn't written: `workshop keep` says why, and a learn sweep leaves it alone. Where an agent's commit adds or changes one, the run stops as the step ends: rewrite the commit and retry. A pass, or a retry without rewriting, keeps it, and the handover lists those in the branch's commits once workshop commits for the PR, or a reply finishes. If the agent had already pushed it, workshop can only report it, so change the secret. Where the PR opens before the reviews, [`gitleaks` reads the commits before the push](pipelines.md#gitleaks-reads-the-commits-before-each-push). `gitleaks` knows more kinds of secret than the shapes above.
- The handover lists under `Sets rules` every file the branch changes that sets rules: `CLAUDE.md`, `REVIEW.md`, `AGENTS.md`, `CODEOWNERS`, `.mcp.json` and git hook configs anywhere, and anything under `.claude/`, `.github/`, `.workshop/`, `.husky/` or `.githooks/`. They're committed like any file, so look at those first.
- It lists under `Changes checks` every file the branch changes that sets tests, linting, type checks, coverage, commit hooks or CI, as a change there can make a proof pass by weakening it. That covers test runner config such as `pytest.ini`, `conftest.py`, `jest.config.*`, `vitest.workspace.*`, `playwright.config.*`, `cypress.config.*`, `karma.conf.*` and `.mocharc*`, coverage config such as `.coveragerc`, `.nycrc*`, `.c8rc*` and `codecov.yml`, lint and type check config such as `ruff.toml`, `eslint.config.*`, `biome.json*`, `pyrightconfig.json`, `.pylintrc` and `.golangci.toml`, `.pre-commit-config.yaml`, and CI files such as `.github/workflows/`, `.travis.yml` and `bitbucket-pipelines.yml`. A `pyproject.toml` or `setup.cfg` counts only where a section that sets a check changes, such as `[tool.pytest.ini_options]` or `[flake8]`, or where it won't parse, so a dependency bump doesn't. The shadow verdict never approves one, and workshop never merges without your go. A CI or conflict fix that changes those files waits for you, even on a draft.
- For such a file, or one in `key_files`, that go comes from [you, not the Principal](../../plugins/workshop/workshop/features/key_files.md). One exception: a Dependabot version bump of a GitHub action.
- A repo can hold or stop a run by what a step changed or ran, such as a new file in `migrations/`. These [diff rules](../../plugins/workshop/workshop/features/diff_rules.md) are off until you or the repo adds a `diff-rules.toml`. That page has one to copy.
- Hooks run outside the deny list, so before an agent starts, workshop reads `.claude/settings.json` in the checkout, on disk even where git ignores it, and in `HEAD`. Hooks that don't match the ones where the branch left its base, on the base now, in your main checkout, or on the PR of a run started from one, stop the run. Restore the file and retry, or retry as it is to accept those hooks. Only a retry by you accepts them, on the board or in your own terminal. A retry from a Claude session [doesn't count as yours](../../plugins/workshop/workshop/features/without_me.md#how-workshop-knows-a-command-is-yours). A work item comment, `workshop resume` and the Operator don't accept them either. The stop gives a short hash of each set of hooks, and where it is. The hash is the first 32 characters of the SHA-256 of the hooks alone. Your retry accepts the hooks with a hash in the last stop, and no others. Read that stop before you retry. Hooks that differ from those stop the run again. That stop says they changed. So does each later stop, until a retry accepts them or finds the file restored. Until a retry does either, a talk beside the run opens in your main checkout. A `send-to` follows the same rule. Neither one accepts hooks while an answer waits for a free slot. The run stops over them again.
- What that check misses: plugins and skills can bring hooks too, `statusLine` and `apiKeyHelper` run commands as well, and an agent already running reloads hooks by itself, so your answer to it and a request for its brief go ahead unchecked. A review runs with the hooks of the PR it reviews.
- Workshop and `wt-open pr:<N>` run no set-up hooks for a fork PR, as they run its code. A failed call to GitHub counts as a fork.
- To change `.mcp.json` or a file in a `.claude` folder, an agent writes a diff. Then it stops. Only you can apply it, with a yes in a terminal that prints the diff: see [Changing a protected file](../../plugins/workshop/workshop/features/protected_edit.md). Run agents and the Principal are refused the command. `[principal] allow` doesn't lift that. A yes also accepts the hooks in that diff. It accepts none where other hooks would already stop the run. A [lock on these files](#the-lock-on-protected-files) stops a run agent editing them itself.
- Git reads `origin/main` as a local tag or branch first. Workshop reads the branch on origin by its full name, `refs/remotes/origin/main`. Agents, prompts and you use the short one. Workshop stops where the clone has a tag or local branch with that short name. It checks the names of the base, the foot of a stack and the branch of the PR. It checks before a step, restart, review, push or merge. It reads the clone alone and deletes nothing. For a tag, delete it on GitHub first, or a fetch brings it back. Then delete it in the clone and run `workshop retry`. A handed over stacked run is not stopped. You are told, and its branch moves once the name is gone. A local branch can be renamed. A refused merge needs a new go. A running `qa` or preflight command finishes first. A tag made and deleted during one step is not seen.

### Whose comments steer a build

`[repos.<name>] steers` lists the logins whose comments steer. With no list, or an empty one, the login workshop runs as is the one who steers. GitHub logins match in any case. A bot matches only as `<name>[bot]`. On Jira an entry is an account ID. For a repo on Jira, list GitHub logins too, as replies happen on GitHub. `workshop doctor` prints who steers. The list covers GitHub and Jira. It filters no Markdown folder and no `command` source.

- `work-item.md` holds comments from those people alone, each with its time. One line counts what it leaves out.
- A comment last edited by someone off the list counts as theirs. It is left out, as is one from a deleted account.
- Some comments start with `comment_prefix`. From someone who steers, they go under a `Background only` heading. They never override the description. Yours go there even where the list omits your login.
- On Jira, workshop leaves out a `design.md` or `requirements.md` from anyone off the list. It keeps any file from the account it runs as. Files of a blocker and of a new part follow the same rule.
- With `steers` set, replies and ratings go by the list too, with no check of who can write. The bots in `bots` still count for replies. With no `steers`, replies and GitHub ratings check who can write. A Jira rating reads every comment.

`[repos.<name>] other_comments` says what happens to a comment on a work item from someone off the list:

| Value | What happens | What it costs |
|---|---|---|
| `suggest`, the default | A model with no tools [sums it up](../../plugins/workshop/workshop/features/other_comments.md). Only your yes puts the sum-up in the brief | A small model call for each new comment. A risk that a stranger steers you through the sum-up |
| `ignore` | No model reads it | You may miss a good idea |

The words of the comment never go into a prompt with tools. The sum-up still comes from them, and the Principal can read it on your list.

The model that writes it has no tools. A sum-up has three sentences at most, and workshop drops one that copies the comment. These cut the risk but don't end it, so read each sum-up before you take it.

### Work of others on a branch

Right before each force push, workshop compares its local branch with the branch on GitHub. It stops where the push would drop a change that someone else made. It also stops for a change it can't place.

Workshop reads the reflog to tell who made a commit. A commit is the run's own if the worktree wrote both the commit and its author line. That line is the name, email and time of the author. The worktree wrote it if it made a commit with that line at that same time. A copy keeps the line of its source. So a copy of a commit that someone else wrote counts as theirs. If either has no reflog entry, workshop takes the commit as someone else's.

A squash or an amend can put work of someone else in any commit. A check before a force push marks the run if it finds their commit.

The mark counts for each run on the same branch of the repo. Git drops old reflog entries, so workshop never clears the mark, not even on a restart. With the mark, workshop trusts no dropped commit. It stops for each one whose change isn't kept, commits of the run included.

A change counts as kept in one of these cases:

- The files on the local branch already hold the change, down to the indentation.
- The local branch has a copy of the commit. A copy made in a conflict can have other content.
- The commit is a merge that adds nothing to a clean merge of its parents.

Workshop reads the reflog to learn which commit each copy was made from. Only a new commit counts as a copy. Where a rebase leaves an earlier copy unchanged, workshop keeps the source it has for it. Where a rebase started from another branch, workshop can't tell the source.

A cherry-pick of a commit titled exactly `fast-forward` can stop the push for no reason. Git logs it like a cherry-pick that makes no commit. To clear it, run the command in the stop. Where that hits a conflict, keep your version and finish with `git commit --allow-empty`.

After a rebase, a copy has the author, date and title of its source. Two commits can share all three. If one of their two copies is gone, workshop can't tell which. It then takes both commits as lost, unless the files already hold the change.

The stop lists each lost commit, its author and the command that puts it back. It cuts an author name at 40 characters. Run the command in the worktree, then retry. The `-x` in the command writes the id of their commit into the message of the copy. Without it, workshop can't tell where the copy came from.

To leave the listed commits out, push the branch by hand. Where git fails, workshop pushes nothing. A restack logs `check_failed`. Any other push stops the run.

Workshop can't see a mark in [a run file it can't read](run-files.md#a-run-file-that-cant-be-read). While there is one, a push that would drop a change waits. That goes for commits of the run too. The next tick tries again.

Known limits:

- Workshop checks its own force pushes. A force push by hand can lose their work, or hide it from a later check.
- The mark comes only from a check before a force push. Their commit can leave the branch and GitHub before the first check on that branch. By default, git drops its reflog entry after 30 days. If the first check comes later still, workshop never sees their commit. A later push can then lose their work, if a run had committed it again as its own.

## What an agent is kept from

**What an agent can't do.** Every agent starts with prompt suggestions off, so the next-prompt ghost text can't turn into a command that workshop never sent. Claude Code can put an offer, `Teach auto mode about your environment?`, over an idle agent. The Enter that ends a prompt would pick `1. Yes` and open the dialog `You already have auto-mode entries`. So before each prompt workshop reads the agent's screen, and sends `esc` only where the offer or that dialog shows. It never picks a choice that writes your settings. If `esc` leaves either on screen, or a prompt still fails with `agent_blocked` or `timeout`, the run stops with the text on the pane, and with the offer or dialog named: press `esc` in the pane, then retry. Every agent also starts with a deny list for what git history can't undo, and what speaks for you:

| Kept from | Commands |
| --- | --- |
| Rewriting or deleting on the remote | `git push` with `--force`, `-f`, `--force-with-lease`, `--mirror`, `--delete`, `-d` or a `:branch` refspec |
| Pushing to the base branch | `git push` of `<base>`, `HEAD:<base>`, `feature:<base>`, `+<base>` or `refs/heads/<base>`, quoted or not. A run's agent is refused the base of its run. It is also refused the base of every repo in the config, and so are a talk and the Principal |
| Skipping the repo's commit checks | `git commit --no-verify`, and `-n` straight after `commit` |
| Losing work or history | `git reset --hard`, `clean -f`, `branch -D`, `tag -d`, `update-ref -d`, `reflog expire`, `gc --prune`, `checkout --`, `restore`, `stash drop` and `stash clear` |
| Speaking or deciding for you | `gh pr merge`, `review`, `comment` and `close`, `gh issue comment`, `close` and `delete`, `gh issue create`, `new` and `edit` (the Principal alone may use those three), `gh issue close`, `gh issue comment`, `gh pr comment` and `gh pr close` (the Principal alone may use those four, with `work_items` in `[operator] act`), `workshop reset-auto`, `workshop prepare` and the `workshop` commands that act for you. The last are the ones under "Acts for the person" in the `use-workshop` skill, but `follow-up`, which a run agent runs when you ask. `workshop talk`, `workshop wait` and `workshop lead --fresh` are refused too, and so are `herdr pane run`, `herdr pane send*` and `herdr agent prompt`, which type into another pane. A flag before or between the words doesn't get round this. With a flag before or between the words, `herdr agent send-keys`, `agent start` and `terminal session control` are refused too. So is `--session` anywhere after them. Run agents keep the plain forms of those three. A rule on `reset-auto` matches the words anywhere, so it refuses a grep or a commit message that names it. The others start at the command, behind `uv run`, `env`, a full path, a shell or `python3 -m`, so a grep that names one still runs. There is one exception. An `=` before a refused name gets the line refused, as in `rg a=b 'workshop prepare'`. A rule that starts `*=* *` does this. It stays to catch `FOO=1 sudo`, `exec` and `setsid`. Claude Code [skips `FOO=1`](https://code.claude.com/docs/en/permissions.md) but none of those three. For a commit message like that, use `git commit -F <file>`. A script or `python3 -c` gets past these rules. Only the `workshop` commands and a base push meet [a second check](#checks-where-the-act-happens). The Principal merges through `workshop merge` and queues through `workshop queue` alone, which [hold it to the settings of the repo](../../plugins/workshop/workshop/features/without_me.md). `decisions`, `digest`, `reconcile` and `workstream` are refused only with the words that act, such as `go` or `apply`. A run agent's acting rules are in the launch flags alone, never in `.claude/settings.local.json`. The Principal and `talk` sessions skip the acting and `prepare` rules, but are still refused `reset-auto`. A Lead has these rules in both its settings files and refuses `follow-up` too. It may still run `workshop start`, the plain forms of `herdr agent start` and `herdr agent prompt`, but not with a flag such as `--session` ([The Lead](operator.md#the-lead)). A step may lift some for its own agent with `workshop_commands`. A herdr restart resumes an agent with a bare `claude --resume`, which drops the flags. A `PreToolUse` hook (`workshop acting-guard`) in the local settings then refuses these commands to a resumed run agent. Each start writes a record of its role before the agent runs: `run` for a step agent with the commands its step grants, `talk` for a talk. The guard refuses only a session recorded as `run`, and lets through what its grant names, so a resumed live check can still `start`. The record is written at every start, with or without `read_only_token_file`. A session with no record, such as your own, passes, unless it sits in `~/.herdr/worktrees`, as a run agent can move its own record. A record that exists and can't be read refuses the acting commands, and so does a folder of records that can't be written. The guard honours `[agents] allow`. It refuses a call it can't read, as only exit 2 stops a command. A run agent that rewrites its own record as `talk` still passes, as no rule can stop an agent faking a file it can write. This gap is accepted: the guard narrows it and can't close it |
| Ending other runs' processes | `pkill` and `killall`, a `kill` fed by `pgrep`, `pidof` or `xargs`, and a `kill` of process id `0` or a negative id. `kill <pid>` with a positive id stays open. `pkill` and `killall` are refused at the start of a command, behind `env`, a full path or a shell, so a grep or a commit message that names them still runs. An `=` before the name gets it refused. The Principal is spared these |
| Deleting on GitHub | `gh repo delete`, `gh release delete`, and writes through `gh api` |
| Changing what workshop decides from | writes to workshop's config folder, to its state folder except the run folders under `runs/`, to `work-item.json` in a run folder, and to `~/.local/state/workshop-suite`. The [records of each run](run-files.md#records) are under `records/` in the state folder, so this covers them too. The Bash part is best-effort |
| Writing the verdict of a check | writes to the run folder of a second check or a second AI review, by all but its own agent. The Bash part is best-effort |
| Clicking or typing for you | the Principal is refused `workshop question-guard` and `workshop typed-go`. It is refused writes to the saved goes and to the transcripts of its chat. It is also refused `herdr agent send-keys`, `herdr agent prompt`, `herdr pane run` and `herdr pane send*` to its own pane. [Your click](../../plugins/workshop/workshop/features/without_me.md#what-proves-the-click) or [your typed go](../../plugins/workshop/workshop/features/typed_go.md#what-proves-you-typed-it) lets it queue a work item the list leaves out. No Claude session settles a gate without one of the two, with one exception. At low or medium risk, the Principal can [settle a gate after the merge](../../plugins/workshop/workshop/features/release_steps.md#the-principal-settles-a-gate) with proof |
| Lifting this list | edits to Claude's settings files |
| Widening its own rights | edits by the file tools of a run agent to any `.mcp.json` and any file in a `.claude` folder, at any depth in the worktree |

Some rules refuse a command after `uv run` or `uvx`, such as `uv run pkill`. They refuse it after [`workshop suite`](commands.md#this-machine) too. There they match any text with `workshop suite`, then `uv`, then the denied words. A grep or a commit message that quotes one is refused.

Each rule on `gh` holds behind `env`, `sh -c`, `bash -c`, `bash -lc`, `zsh -c` and a full path such as `/usr/bin/gh` too. An `allow` that lifts the plain rule lifts those forms too. A second check and a Lead still refuse all of `gh` there. Those forms match any text after `env`, the shell or the path, so they refuse some harmless commands. `env CI=1 pytest -k 'gh pr merge'` is one, and `/usr/bin/git commit -m 'Refuse /usr/bin/gh pr merge 5'` is another. A plain `grep` or `git commit` that quotes a `gh` command still runs. These get past: `bash -e -c`, a script, a `gh` alias and a relative path such as `./gh`. Four more forms match no rule of a run agent:

- A full path to `env` or a shell, as in `/usr/bin/env gh pr merge 5` and `/bin/bash -c 'gh pr merge 5'`. No session has a rule for these.
- A runner such as `uv run` before the shell, as in `uv run bash -c 'gh pr merge 5'`. It gets past a second check and a Lead too.
- A variable before the shell, as in `A=1 bash -c 'gh pr merge 5'`. It matches no rule of a second check or a Lead either. All three should still refuse it, as Claude Code [skips `A=1`](#spaces-between-words). No test tries that on a live agent.
- A flag before the verb, as in `gh pr --squash=true merge 5`.

The Principal refuses the last three examples. Behind a runner or a variable, it has no rule for a quote or `;` straight after `merge`. `uv run bash -c 'gh stack merge'` and `A=1 bash -c 'gh stack merge; true'` match none, and nor does `bash -c 'gh pr --squash=true merge; true'`.

The git rules hold after `git -C` and `git -c` too, behind a full path such as `/usr/bin/git`, and inside `sh -c`, `bash -c`, `bash -lc` and `zsh -c`. Those wrapped forms are matched more loosely, so they can refuse a command that only mentions a denied one, such as a commit message with `push -f` in it. Every `git restore` is refused, as a rule can't spare `--staged`: `git reset <path>` unstages. A message that mentions ` --no-verify` is refused as well, so pass such a message with `git commit -F`. `gh api -X GET` and `gh api graphql` are refused too, so a read puts its parameters in the path. The config folder is the one holding `config.toml`, with your `repos`, `pipelines` and `prompts` folders, wherever `WORKSHOP_CONFIG` and the like put them. Where the folder of `config.toml` also holds your home, the state folder or the checkout, only the file is denied. File tools are refused all of it. Bash rules refuse redirects, `tee`, `sed -i`, `mv`, `rm`, `truncate`, `dd of=` and copies into the config folders, `events.jsonl`, `audit.jsonl`, `audit.json`, `agent-settings/`, `lead/`, `principal/`, `workstreams/` and `~/.local/state/workshop-suite`, and `rm` or `mv` of the state folder, written as a full path, `~/` or `$HOME/`. Claude Code never matches the `$HOME/` rules on `ln`, `rsync`, `install`, `truncate` and `dd`. It refuses those writes by the rule on the full path. The rules on `etags/` and on `work-item.json` of a run match any Bash command with that path in it. They refuse a read too. The other state files, such as `queue.json` and `runs/*.json`, have only the file tools' rules, which Claude Code's docs say it also checks redirect, `tee` and `sed` targets against. A relative path, a script and other wordings can get past, and one run's agent can still write another's run folder, unless that holds a check or a second AI review. Reading is otherwise open, but a command which only mentions the config or state folder can be refused, such as a copy out of it with a flag (`cp -r`, `rsync -a`), or a `grep` or `echo` whose quoted text has the path after `>`. `allow = [".config/workshop"]` lifts the rules for the config. A plain `git commit` and `git push`, `gh pr create`, `gh issue view` and `list`, and `gh run rerun` aren't denied. No token stops an issue opened on a public repo, as GitHub lets any token do that, so the deny list is what refuses it. It matches the text of a command, so `gh issue -R <repo> create` gets past it, and so does `gh api` where `[agents] allow` lifts that rule. The engine runs `gh` itself, so it still files work items, and `workshop follow-up` still files in Jira. A publisher set up to run `gh issue create` needs `allow = ["gh issue create"]`. The list goes in as a settings file passed by flag, kept in `agent-settings/` in workshop's state folder, and into the checkout's `.claude/settings.local.json`, which a resumed agent reads. Workshop puts that file back if it changes. A worktree you already had keeps the list in its local settings until the worktree goes. A base rule after `git -C` or `git -c` can also refuse a commit message with ` push ` and then the base as a word. Pass such a message with `git commit -F`. A Lead has a longer list of its own, and the Principal is the one session spared the three `gh issue` rules. With `work_items` in `[operator] act` it is spared `gh issue close`, `gh issue comment`, `gh pr comment` and `gh pr close` too, and no other session is. Even then `gh pr close -d`, `--delete-branch`, `--delete-last` and `--edit-last` stay refused. The brief of the Principal tells it to start each comment with `comment_prefix`, and nothing checks that, as a deny rule can't read the body. A blocked run takes an untagged comment as yours. `work_items` logs no event. Close the Principal and open it again to pick it up. `[agents] allow` lifts deny rules for every run's agents, as `[principal] allow` does for the Principal: `allow = ["gh api"]` lets them read review threads through `gh api graphql`, and write through `gh api` too. An agent picks it up when it next starts.

The acting guard splits a command at `&&`, `||`, `&`, `|`, `;`, `(`, `)` and new lines. This way it refuses `true & workshop approve r/5` and `$(workshop approve r/5)`. It reads [other spacing](#spaces-between-words) as one space. It splits inside quotes too. That can refuse quoted text after any of those marks. A commit message with `(workshop approve r/5)` in it is one case. Use `git commit -F <file>` for that. The acting guard judges `workshop` and `herdr` commands alone.

The hooks of a run agent run `~/.local/bin/workshop`. They work where that folder isn't on `PATH`. With no link, the acting guard and the [hook on spacing](#spaces-between-words) refuse each Bash call.

A run agent is also refused each command from a [feature file](commands.md#feature-files) that lacks `reads=True`. A broken feature file stops all those commands from running, whatever its import raises. The guard then adds no rule for them, as failing there would block every Bash call that names `workshop`.

The deny list of a [second check](../../plugins/workshop/workshop/features/second_check.md) also covers `git push` and `gh` writes. Behind `env`, `sh -c`, `bash -c`, `bash -lc`, `zsh -c`, `workshop suite` and a full path, all of `gh` is refused, reads too. `git push` is refused there as well. A Lead has the same rules, but `git push` behind `workshop suite` gets past them. Where `read_only_token_file` is set, the checker gets that token, as each read-only step does.

Deny rules keep other agents from writing the report of a check. Workshop also [refuses a changed or swapped report](../../plugins/workshop/workshop/features/second_check.md#workshop-refuses-a-changed-or-swapped-report). [What gets past](../../plugins/workshop/workshop/features/second_check.md#what-gets-past) lists the gaps.

These rules match a command's text, so they stop mistakes and ordinary injected instructions, not a determined agent. [Two more checks](#checks-where-the-act-happens) sit behind them for `workshop` commands and base pushes. These get past them, among other wordings: `-n` further along a commit, such as `git commit -a -n` or `-an`, `-uf`, `git push origin +branch`, `git push --all`, a bare `git push` while on the base, another shell or option order such as `bash -e -c`, `env git`, a relative path such as `./git`, a script, a hook an agent writes into its settings, which Claude reloads while it runs, and a push from a one-off `claude` call of workshop's own. Workshop leaves the base rules out of that call. This keeps the deny list short, as auto mode limits its size. `workshop doctor` checks the list on a real launched agent. It also has that agent run a short background command, and fails if its transcript lacks a field that `workshop/transcripts.py` reads for cost or for work still running, naming it. If the agent runs no background command, doctor says what went unchecked. The fields of Claude Code's usage-limit refusal and of its own "Usage limit reached" notice are only checked on a launch that meets the limit. Stopping a task, background agents and a notice taken up mid-turn are never checked.

Deny rules keep each agent from the token files in the config. They refuse the `Read` of one and a Bash command that names one. That covers the `[github]` keys and `token_file` of [`[dashboards]`](../../plugins/workshop/workshop/features/dashboards.md). The Grafana one stays covered inside a live check. A path in another spelling gets past.

Each step tells its agent not to do a denied command another way, and to stop only where the work can't be finished without it. It is an instruction, so nothing enforces it. See [denied calls](../../plugins/workshop/workshop/features/denied.md) for the exceptions, what workshop counts and what it keeps off the work item.

In a run with the `acceptance-tests` step, every other step's agent is also refused the `Read` and `Edit` of `hidden-tests/` in the run's folder, and any Bash command that names `hidden-tests`, at launch and on a resume. That covers `cat`, `head`, `grep`, `cp` and an interpreter given the path, however the path is spelled. It also refuses a command that only mentions the name, such as a `grep` of the code for `hidden-tests` or a commit message holding it. A command that reaches the tests without naming the folder still gets past: a glob such as `hidden-*`, `grep -r` or `find` over the run folder, a variable, or a script. Workshop doesn't block those, but flags them: after each round of a step, from the tests' being written until proof copies them in, and again once it has taken them out, it reads that round's transcripts, and logs a `hidden_touched` event when a call names the folder (in full, with `~` or with `$HOME`) or an output holds a line of a test that isn't in the plan, the work item or the code at the base. The run's card shows it as `Hidden tests:` and so does the handover, saying which step and where a call was refused. That line never quotes a test, and the flag changes no verdict. It reads no more than that: a call that names the folder some other way is caught only when its output quotes a test, and while proof has the copies in the worktree nothing is read. A talk beside a stopped run and the Principal aren't refused them at all. Only Claude Code's sandbox would close these, and workshop's agents run without it. To check the refusal on a real agent, run `workshop doctor --probe`.

Older sets of hidden tests sit inside `hidden-tests/`, so the same rules cover them. The `Read` and `Edit` rules also cover a `hidden-tests-<n>/` folder beside it. A writer that starts after a build is told to read a copy of the code from before it. It tries its tests in that copy, `before-build/`. The copy is inside `hidden-tests/`, so the same rules cover it. Nothing stops it reading the build in the worktree or in git history.

### The lock on protected files

A protected file is any `.mcp.json` or any file in a `.claude` folder. It can give an agent more rights, so the file tools of a run agent can't edit it. The rule is in the launch flags of the agent. It is in `.claude/settings.local.json` of the worktree too, so it holds for an agent that herdr resumes.

The local settings bind a session of your own in that worktree too, and a talk there. That lasts while any run works or waits in it. After that, workshop takes the rule out of the local settings. It does so when it hands the work over. It does the same when a fix, a reply or a review ends, and when you drop a run.

- The flags of an open agent keep the rule after the run ends.
- `[agents] allow` doesn't lift it.
- The launch flags of the Principal, Leads, talks and one-off calls lack it.
- A script gets past it. After such a write, only changed hooks in `.claude/settings.json` stop the run.

### Spaces between words

A deny rule is text, with one space between its words. Claude Code matches it to each command in a call. It looks inside brackets and past words before a command, such as `FOO=1` or `sudo`. It reads most other spacing as one space, but its docs don't promise that.

A hook of workshop makes sure. It joins a line that ends in `\` to the next one. It never joins a comment to the line below. It reads a run of spaces or tabs as one space. Then it refuses what a rule matches, also inside `bash -c '...'`. With its one `*` at the end, `gh pr close *` also matches `gh pr close`.

The hook is on for the Principal, each Lead, run agent and talk. One-off `claude` calls have it too. It reads the deny rules of that session. A rule that `allow` lifts stays lifted. Where the hook can't read the rules, it refuses each command with other spacing.

These get past the hook:

- Text in the body of a heredoc, even one that a shell runs
- A command behind an option that takes a word, such as `sudo -u me`. Only Claude Code checks it

### An agent's test commands

A hook of workshop refuses a Bash call that runs tests outside the [pool of cores](commands.md#sharing-the-cores). The refusal gives the forms to use. Every agent that workshop starts has the hook. A run agent keeps it after a resume. The hook leaves a session of your own alone, even one you resume.

It looks for `pytest`, `unittest`, `bats` and `npm test`. It also takes a `test_*.py` or `*_test.py` file run by its path. It reads inside `sh -c`, `bash -c` and `zsh -c` too.

List any other test runner of a repo in [`test_runners`](config.md#reposname), such as `"npx jest"` or `"make test"`. The hook then refuses each call that starts with those words. It skips words that launch a program, such as `npx` or `timeout 60`. With `"npx jest"` listed, it refuses a plain `jest` call too. The list holds in that repo and its worktrees. For an agent in no repo, all lists count.

The hook is best effort: any other call goes through, such as a script. An option between the listed words can get a call past. With `"npm run e2e"` listed, `npm --prefix web run e2e` goes through. One bad `test_runners` entry in any repo turns off all lists. So does a config the hook can't read.

Run a script as `workshop suite --files -- bash <script>`. `workshop suite` refuses some calls, such as `make test`. Put those in a script too.

### A command that prints the environment

A variable can hold a secret. So a hook of workshop stops a Bash call that prints every variable, before it runs. It says to name the one you need, as in `printenv NAME`. Every agent that workshop starts has the hook, and a run agent keeps it after a resume. A session of your own has none.

It stops these:

- `env` with no command to run, such as `env | grep X` or `env A=1`
- `printenv` with no name
- `export`, `export -p`, `declare -p`, `typeset -p` and `set` with nothing after them
- a read of `/proc/<pid>/environ`

It looks past a full path, `sudo` or `timeout`. It reads inside `bash -c` and `$(...)`, and each place in a chain. A name in quotes, a heredoc or a commit message is only text. Where it can't read a command that holds one of these names, it stops that too.

The hook reads the command alone. A program that prints the environment from inside goes through, such as `python3 -c` or a script. So does a command on another machine or in a container.

### Checks where the act happens

These checks don't read the text of a shell command. So `env git` or a script meets the same check as the plain form.

The Principal also checks the words `gh` gets. So a variable can't hide [the delivery label](../../plugins/workshop/workshop/features/without_me.md#the-guard-on-the-delivery-label). [Limits of the guard](../../plugins/workshop/workshop/features/without_me.md#limits-of-the-guard) lists what gets past.

`workshop` looks at what started it. It reads each parent process for a Claude Code session. It reads `CLAUDE_CODE_SESSION_ID` too. It refuses a run agent each command that acts for you. A step or `[agents] allow` can lift one. The message names the command and the session.

It also refuses some sessions with no record. Those start in a run worktree under `~/.herdr/worktrees`, until the run merges, closes or finishes. The refusal takes in a session you open there by hand. It takes in `!workshop approve` in the pane of a run agent too. Run those from your own terminal.

Workshop puts a `pre-push` hook in the worktree of each run, before each agent starts or resumes. So does the checkout of each extra reviewer in the [reviewer panel](../../plugins/workshop/workshop/features/panel.md). The hook refuses a push or a delete of a base branch. That means the base of the run and of each repo in the config. It refuses you too, so push a base branch from the main checkout.

The same worktree gets a `pre-commit` hook. It refuses a commit with an added line that [looks like a secret](#safety). It gives each one as `path:line`, never the value.

The hook reads what the commit would take, not the file on disk. It refuses you too. To skip it, run `git commit --no-verify`.

Where the hook can't run its check, the commit goes through. Git then prints `the check for secrets did not run on this commit`. The hook can't see a secret in these:

- A clean merge, a rebase, a cherry-pick, a revert or `git am`. The hook doesn't check those.
- A file that is secret by its name alone, such as `.env`.
- A binary file.
- A change that a hook of the repo stages after the check.

[The check as the step ends](#safety) reads all of these but binary files.

The hooks of the repo run after the hook of workshop. Workshop adds an `includeIf` entry to the config of the repo. The entry sets `core.hooksPath` for that worktree alone. It stays after the worktree goes. Git reads it again for a new worktree of the same name. A tool that installs hooks, such as `pre-commit install`, can refuse to run there.

An agent runs as you, so it can still get past these checks on purpose:

- It leaves its parent process and cleans its environment at once.
- It deletes its record and the session file of Claude Code, then leaves the worktree.
- It rewrites its own record as `talk`, or points `HOME`, `XDG_STATE_HOME` or `WORKSHOP_CONFIG` at its own files.
- It hands the command to another program, such as another pane, `systemd-run`, `at` or cron.
- It calls the Python code of workshop and skips the command line.
- It runs `git push --no-verify`, sets another `core.hooksPath` or edits the hook or its config.
- It merges or writes through the GitHub API.
- It sets `WORKSHOP_VIA=board` in a script, where no deny rule can read it. Workshop then treats the command as your key press on the board.
- It comments on the work item from your login and leaves out `comment_prefix`. Workshop takes that comment as yours.

The last two pass a command or a comment off as yours. Either can clear a stop that is yours, such as [a stop for spend](operator.md#a-stop-for-spend).

A ruleset on GitHub holds the base branch against everything in this list.
### A token that can't act as you

By default an agent has your `gh` login. To give agents less, make a [fine-grained token](https://github.com/settings/personal-access-tokens) for the repos workshop runs in, with these repository permissions and no others:

| Permission | Access |
| --- | --- |
| Contents | Read and write |
| Pull requests, Issues, Actions, Commit statuses, Dependabot alerts | Read-only |

Save it in a file only you can read (`chmod 600`), and name the file:

```toml
[github]
agent_token_file = "~/.config/workshop/agent-token"
```

The `gh` and `git` of each agent then use it: a run's agents, a talk beside a stopped run, and workshop's single calls. No agent holds it: see [How an agent gets its token](#how-an-agent-gets-its-token). Workshop's own pushes, PRs, reviews, replies, reruns and merges keep your login. So does the Principal, unless you set `lead_token_file` below. A token file that's missing, empty or unreadable stops every command. Without `agent_token_file`, nothing changes.

A step that only reads can hold a second token that can't write. Make it with the same steps, with Contents, Pull requests, Issues, Actions, Commit statuses and Dependabot alerts all read-only and nothing else, and name its file:

```toml
[github]
read_only_token_file = "~/.config/workshop/read-only-token"
```

Who gets which token, with this key set:

| Who | Token |
| --- | --- |
| A step with `read_only = true`, after the pipeline's own changes | Read-only |
| Any other agent step, including `after-merge` and `restack` | `agent_token_file`, or your `gh` login without it |
| A talk beside a stopped run | Read-only. It is told to commit, push and post nothing |
| Workshop's single calls, and the triage agent that looks at a stopped run | Read-only |
| The call of an agent publisher | `agent_token_file`, or your login, as it writes |
| The agent in your-review | The token of its own step. In `delivery` that is `tasks`, so read-only |

Without `read_only_token_file`, each of these gets what it did before. The run's own agent starts again, as a new agent, where its next step needs the other kind, including after the key is removed. Workshop records the kind of each session by its id, in `agent-settings/sessions/`, before the agent starts. In a live check, the outer workshop keeps the record. The kind comes from that record alone, on a start and on a resume. The record stays after the session ends, so a command left running keeps its token. An agent that points `XDG_STATE_HOME` or `WORKSHOP_CONFIG` at files of its own can still change it on purpose.

After a `/clear` the session has a new id. With both keys it gets a new record, for the read-only token. With only `read_only_token_file`, a cleared builder runs on your `gh` login, as it did before the clear. With that key and no `agent_token_file`, `workshop doctor` warns that builders use your full `gh` login. A talk is closed when any builder starts in the worktree, including a fix run's, and when you answer a live agent. A restart of the run keeps the record of its talk. With both keys set, a Claude session of yours in a delivered worktree gets the read-only token. It can't push with it.

The Principal and each Lead can use a token of their own, so a slip there uses that token by default. They can still reach your own `gh` login. A command that drops `GH_TOKEN` and `GH_CONFIG_DIR` and runs the real `gh` reads your own config. [Deny rules](#what-an-agent-is-kept-from) refuse some such commands. They refuse more of them for a Lead than for the Principal. A script gets past them.

To use a token, name its file:

```toml
[github]
lead_token_file = "~/.config/workshop/lead-token"
```

The `gh` and `git` of the Principal then use it on a fresh open, on `--continue` and on a resume after a herdr restart. So do the `workshop` commands the Principal runs. A repo command or an agent that such a command starts gets none of it. A merge the Principal starts can wait in `MERGING`, and the tick from the timer ends it with your login. Without `lead_token_file`, the Principal starts as before.

The Principal merges, marks drafts ready, updates branches, pushes, replies, files work items and reads alerts, so pick GitHub permissions for what it may do. Each was tried with the Principal token in a spare repo on 2026-12-21:

| Action | Permission to pick | Tried |
| --- | --- | --- |
| Read PRs, commit statuses, checks and Actions runs | Metadata, Commit statuses, Actions and Checks, all read | Works |
| Read code scanning and secret scanning alerts | Code scanning and Secret scanning alerts, read | Works with both set to read-only. Secret scanning read fine. Code scanning gave 404 "no analysis found", which means no scan has run on the repo |
| Read Dependabot alerts | Dependabot alerts, read | Not tried, as alerts were off on the repo |
| Push, open a PR, reply, review, update a branch | Contents and Pull requests write | Push, new PR, reply and branch update work |
| Mark a draft ready | Pull requests write | Works |
| Merge past a branch rule | Administration may be needed | The rule blocks a plain merge. `gh pr merge --admin` merged with no Administration permission, as the owner is an admin and the rule leaves admins out |
| Rerun failed checks | Actions write | Works |
| File and label work items on GitHub | Issues write | Works |
| Push under `.github/workflows` | Workflows | Works |

`workshop doctor` checks that the Principal token reads each repo, that git pushes with it and that a push dry run is allowed. It warns 14 days before the token expires, where `origin` is an SSH URL and where others can read its file. Its end note lists the actions it can't test: a merge, a mark ready, a branch update, a rerun, a filed work item, a push under `.github/workflows`, a new PR, a reply, a review, and reads of issues, check runs and alerts. It writes nothing to a repo with the token. A doctor run from the Principal uses the Principal token, and says so. The deny rules on token files cover the Principal too, with the [same gaps](#how-an-agent-gets-its-token).

An agent's push uses the token only where `origin` is an https URL on `github.com`. Over SSH it uses your key. Protect each base branch with a ruleset that requires a pull request and blocks force pushes, with nobody allowed to bypass it, as the token acts as you. Require no approvals if you work alone, as you can't approve your own PR. It stops your own direct pushes to that branch too.

`workshop doctor` checks that the token reads each repo and can push to it, that git pushes with it, and that GitHub refuses it a new label, PR or deploy key. Any token can open an issue on a public repo, so a label stands in for Issues write. For the read-only token it checks that it reads each repo, that git pushes with it, and that GitHub itself refuses it a push, a label and a pull request. Only a refusal from GitHub counts. Where `origin` is an SSH URL the push check proves nothing, and the doctor warns that a read-only agent's push uses your SSH key. Its launch check starts a read-only step's agent, and `--probe` a builder's. Each fails where the agent holds a token from your token files in its environment, and where its `gh` and `git` would use the wrong one. It warns 14 days before the token expires, where a base branch isn't protected, and where others can read the file. Classic branch protection counts only if it requires a pull request, blocks force pushes and applies to admins. Doctor doesn't check who may bypass a ruleset, so let nobody.

The limits:

- It stops an agent acting as you by accident, or on an injected instruction that uses the token it has. It doesn't stop a script that goes looking for your login on disk. Only a separate user or a sandbox would.
- Write access to contents is more than pushing. The token can merge a PR that branch protection lets it merge, and can create or delete branches, tags and releases.
- The repo's `qa` command, and git hooks in workshop's own commits, still run with your login, so code an agent writes isn't covered there.
- A fine-grained token covers one owner, so `doctor` fails, by name, for repos under another owner.
- Agents already running keep the login they started with until they're restarted.
- Take a key out, and a running agent that started with it fails at its next `gh` or `git` call. Put the key back, or start the agent again.
- With no `read_only_token_file`, a step that reads starts on the agent token. Take `agent_token_file` out, and its calls fail. Add `read_only_token_file` too, and they use that token.
- Say an agent started with no `read_only_token_file`. After a `/clear` it gets the agent token. Take `agent_token_file` out, and its calls fail.
- In one rare case, a session gains rights. You take a key out, and another agent starts in the same worktree. A herdr restart then resumes the older agent, and you type `/clear` in it. That session goes by the settings of the later start. With `read_only_token_file` out, it can get the agent token. With `agent_token_file` out, it can get your login.
- An agent on a token can start a `claude` outside its worktree. That one gets the read-only token. With no `read_only_token_file`, its `gh` and `git` calls fail.
- A command the agent in your-review runs through `workshop ci` gets that step's token, so one that needs write access to contents fails with the read-only token.
- A talk opened in your main checkout gets the read-only token by flag alone, and workshop writes nothing to those settings. After a herdr restart it holds your own login.
- The local settings of a run's worktree have `gh` and `git` use an agent token until the worktree goes. That holds for any Claude session there, yours too, also in a worktree you already had that a run used. Your `gh` writes and `hunk-pr-push` fail there. `prefix+shift+u` still works.
- A repo that tracks `.claude/settings.local.json`, or whose `.gitignore` lets it back in, stops the run, as the settings of the agent would be committed.
- The token can't push a change under `.github/workflows`. Don't grant it Workflows: the agent leaves the refused push, and workshop's push carries the change with your login. It can then run on the draft PR with the repo's Actions token and secrets, so look at what the handover lists under `Sets rules`. In `delivery` the push comes [before any reviewer reads the change](pipelines.md#the-draft-pr-opens-before-the-reviews). List `open-pr` after the reviews in [your own pipeline](../how-to/change-a-pipeline.md#changing-a-pipeline) to have them read it first.

**Connectors and MCP servers.** Agents start with none, so Claude may warn that they're blocked by policy. A `fresh` step that needs some names them, by URL for a claude.ai connector (`claude mcp list` shows it) or by name: `mcp = ["https://mcp.atlassian.com/v2/mcp"]`. So can the step that starts the run's own agent, such as `tasks`. That agent keeps them for the later steps it runs and for your review. It gets all of that server's tools, writes included. Such a step has a weaker guard, as it can widen its own list. A resumed agent loses them.

A step that names no server also starts with `--strict-mcp-config`, so Claude Code doesn't read the connectors you set up elsewhere before the allowlist turns them away.

### How an agent gets its token

No agent holds a token in its environment or its settings, so `env` has none to print. A `gh` from workshop is first on its `PATH`. It reads the token file, then becomes the real `gh` with that token, for one call. Git asks the same `gh` for a login to `github.com`. A new token in the file is used from the next call.

- A script has to go through `gh` or `git`. One that reads `GH_TOKEN` finds a made-up value. One that reads `GITHUB_TOKEN` finds nothing.
- Where the token file is missing, empty, unreadable or holds two words, the call fails. The error has the path and no part of the content.
- A call that misses this `gh`, such as `/usr/bin/gh`, gets the made-up value. `GH_CONFIG_DIR` is an empty folder, so a tool that looks there finds no login of yours.
- A `Read` of a token file is refused. So is a `Bash` command that names it in full, from `~` or from `$HOME`.
- A broken file never moves an agent to your login. The hook puts this `gh` on `PATH` for an agent whose record it can't read. It does so before it records a new session or reads the other variables of that agent.

These limits hold:

- An agent can ask for its token, as with `gh auth token` or `git credential fill`. The hook hides what these print, but not what goes to a file.
- While one `gh` call runs, its process holds the token, so `ps` can show it.
- A relative path after a `cd`, or a path in a variable, gets past the rules on the token files. [The hook](#tokens-in-what-a-tool-prints) then hides what the command prints.
- Hooks of the repo and MCP servers don't get the `gh` from workshop. Their `gh` calls fail. Workshop sets `GITHUB_TOKEN` to a blank value for them, in place of one you export.
- Workshop sets `GIT_CONFIG_COUNT` for these agents, so git settings you pass that way don't reach them.

### Tokens in what a tool prints

A hook replaces each token in the output of a tool with `<hidden secret>` before Claude reads it. Every agent, talk and Principal starts with it. It runs for every tool, those of MCP servers and subagents too. [Hide tokens](../../plugins/workshop/workshop/features/hide_tokens.md) says which secrets it misses. The hook reads the same `SHAPES` list as the commit check. It can't clean these at all:

- **A call that fails.** Claude Code lets no hook change the output of a command or an MCP tool that ends in an error. Where that output holds a token the hook knows, the run says so, if there is one.
- **A hook that breaks or runs out of time.** The output goes through as it was. The run says so, if there is one.
- **Another `PostToolUse` hook that rewrites output.** Where two hooks return `updatedToolOutput`, Claude reads the one that ends last. A slower hook of yours can bring a token back, and the run doesn't say so. `workshop doctor` warns where your settings or those of a repo hold one. It doesn't read the hooks of plugins.
- **A token in another form.** The hook misses one that a line break or a colour code splits, and one in base64.
- **`Monitor` events.** No hook sees that text, and nothing reports it. The hook does cover a `Read` of the output file of a background command.
- **Files on disk.** The raw text stays in the output file of a background command. It stays too in the file Claude Code saves for a large output.
- **Telemetry.** By default it gets the size of each result and no text. With tracing on and `OTEL_LOG_TOOL_CONTENT=1` it gets the raw output, token and all. Leave that off.

## Limits

One quiet line sits under the keys, the same on every tab. It reads like `plan 5h 10% (1h0m), week 20% (3d0h)`. Those are the 5h and weekly limits of your Claude plan, with the time to each reset in brackets. Then come CPU and RAM, how old each list is, and `held` when new work waits. In phone mode (`w`), CPU or RAM is there only when amber or red. A list has its age only where its last update failed. `not updated yet` and the warnings stay. A red or amber number means it needs a look. The limits are coloured by whether you'd last until the reset at an even pace, not by how much is used, so 50% used with 15 minutes left stays quiet. Amber is more than 10 points ahead of that pace, and red more than 25, or the limit reached. Ram counts what's available, which includes cache that can be reclaimed.

The Usage tab shows how that went. For each limit it says how your pace ends up, such as `75% lasts to the reset` or `runs out in 1h0m`. It leads with charts: the 5h limit used and spend over the last 24 hours, hour by hour on one time axis, then spend day by day for the last 7 days. An empty column means nothing was recorded. Below are totals for the day, week and month, with peak CPU, RAM and agents, so you can see whether WSL needs more and what uses your limits. `workshop sample` adds a reading every 5 minutes from its own timer, which is on from install and costs no tokens. Samples last 30 days, in `~/.local/state/workshop/usage.jsonl`.

`[throttle]` paces work against Claude's limits, using `~/.local/state/claude-usage.json`. Your hours are local time, by default weekdays from 08:00 to 18:00, set by `work_days` and `work_hours`. Where they differ by day, a `[throttle.hours]` table such as `sat = [8, 23]` replaces both, and a day not listed has none. In your hours it keeps part of the 5h window for your own use: no new work items at 80%, no new agent steps at 90%. At every hour that 90%, `hold_steps_at`, is a ceiling for both. A 5h window that reaches into your hours, even for part of its length, also keeps `reserve`, 10%, from its start to its reset. Otherwise, out of your hours, the 5h window goes by its burn rate, its rise over the last 30 minutes of usage samples. No new work items start if at that rate it would reach `hold_new_at` before its reset, and no new agent steps if it would reach `hold_steps_at`. With less than 10 minutes of samples there's no rate. The week always has to last to its reset: no new work items 5 points ahead of an even pace, no new agent steps 15 points ahead, which clears as time passes. A hold is a break, never a cheaper model. Model choices are yours to tune, from `workshop stats`. The status line saves it, and each tick and board refresh updates it from `claude -p /usage`, which costs no tokens and includes use outside herdr. See `config.example.toml`. Running steps always finish. `/usage` prints text for people, so if it can't be read the saved figures stay. Without the file, or with an old one, work items run one at a time.

An agent step the 5h or weekly limit cuts off before its report doesn't stop. The run shows why it's held, waits for the reset it names, which for the weekly limit can be days off, then tells the same agent to carry on, once. The wait doesn't count against the step's time limit, and typing in the agent's pane ends it. The cut-off is read from Claude Code's refusal record in the agent's transcript, or from its own "Usage limit reached" notice there when it wrote no refusal, never from the screen, the status line or what the agent says. A second cut-off of the step stops it. Talks with you aren't touched.

`build` has no verdict line to say its report is whole. A step of your own can lack one too. Cut off with its report begun, such a step isn't done:

- It waits for the reset, as it does with no report. Where the agent starts work but never replies, the run waits again.
- It stops where Claude Code gives no reset time to wait for. That reason, and the one at a second cut-off, say the report was begun.
- It is done once a later turn ends without a cut-off. The report can stay as it was, and a turn you start in its pane counts.
- Where a read-only step changed files, workshop puts them back before the wait or the stop. It puts nothing back after a commit, or in the checkout of a PR. Nor does it after an edit to a file already changed. In all three cases the run stops at once and says the step changed files.

The limit can also cut off a step such as `tasks` before it writes its verdict line. The run stops if Claude Code gives no reset time. The reason says the usage limit cut the step off. Workshop does not ask the agent for the missing line. A report that has its verdict still counts.

An early reset ends the wait too. Only a reading the tick takes itself counts, never the saved figures. The window that cut the step off must read under 100%. It must also read lower than at the cut-off. A figure under 90% at the cut-off counts as 90%. It is old or from after a reset. A hold on new agent steps keeps the step waiting all the same.

Claude Code can show a menu at the limit, and herdr calls that pane blocked. Where the transcript ends on the limit, workshop waits there too. `prompt_minutes` does not stop this first wait. Nor does a report the agent has begun. An open question from the agent does stop it. Only you can answer that question. Workshop sends the menu no key and no text. When the wait ends, workshop first [looks at what a read-only step changed](operator.md#changes-left-by-a-read-only-step). Then it closes that session. It starts the step in a new one and tells the new agent why.

A second cut-off can stop a read-only step with its agent still at that menu. Then `workshop resume` starts any step but a talk in a new session. Workshop leaves the worktree as it is, your own changes included. With a question open, the step stays with its agent.

A `resume` keeps the session of a talk, even at the menu. There it is your turn to clear the menu in its pane. Any answer for the talk waits until you do.

An answer can be due while herdr can't report on the agent. The run then stops, and your next `resume` tries again.

At the menu, `retry` and `workshop answer` start a new session for a talk. A `retry` with no note always runs the step afresh. The menu takes no text, so a new session gets your note or answer.

Workshop also waits out [GitHub's hourly limit](../../plugins/workshop/workshop/features/github_limit.md) by itself.
