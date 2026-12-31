---
name: set-up-workshop
description: Leads a new user to a first draft PR with workshop. It checks the tools and installs workshop, in full or as the plugin alone. Then it adds a repo, runs workshop doctor and gets a work item started. Use when the user wants to install or get started with workshop. Use it too when they ask to turn on the schedule. For a change to the config alone, use workshop-config.
---

# Set up workshop

Take a new user to their first draft PR. Work through the six steps in order.

## How to run each step

- Run the checks of the step before you ask anything.
- Where a step is already done, change nothing. Say so in one line, then go on.
- Ask one question at a time with `AskUserQuestion`. Put your pick first.
- Get a yes before you install, create a label or edit an issue. Get one before the full `workshop doctor` or the start of a work item too.
- Never ask for a token or password in chat.
- Never turn on the schedule, which is a timer.
- Never tell the user to delete files.
- Where you can't run a command, give it to the user.

## Extras

Asked to turn one of these on, give its link and stop. Change nothing for it.

| Extra | Page |
|---|---|
| Run on a timer | https://github.com/artislismanis/herdr-workshop/blob/main/docs/how-to/run-on-a-schedule.md |
| Chat, such as Slack | https://github.com/artislismanis/herdr-workshop/blob/main/docs/how-to/connect-chat.md |
| Auto-approve | https://github.com/artislismanis/herdr-workshop/blob/main/docs/reference/cost-and-trust.md#auto-approve-eligibility |
| Decision log | https://github.com/artislismanis/herdr-workshop/blob/main/plugins/workshop/workshop/features/audit.md |
| Evidence from your app | https://github.com/artislismanis/herdr-workshop/blob/main/docs/how-to/config-examples.md#a-ui-repo-with-the-evidence-step |

## 1. Tools

Check first. Find the clone of `herdr-workshop`, in this order:

1. `readlink -f ~/.local/bin/workshop` ends in `<clone>/plugins/workshop/bin/workshop`.
2. The folder you are in holds `install.sh` and `plugins/workshop/`.
3. Neither: ask for its path, or for a yes to run `git clone https://github.com/artislismanis/herdr-workshop.git`.

Then check the tools:

```bash
for tool in git claude herdr wt hunk gh jq; do command -v "$tool" || echo "missing: $tool"; done
/usr/bin/python3 --version
herdr --version; wt --version; hunk --version; gh --version
gh auth status
```

Read `pins` in the clone. It lists the oldest herdr, wt, hunk and gh that work. Python must be 3.11 or newer.

With `herdr`, `wt`, `gh`, `git`, Claude Code or Python missing or too old, name each one with its link. Then stop: install nothing until the user has it. Where `gh` isn't logged in, ask the user to run `gh auth login`.

Only the full workbench needs `hunk` and `jq`. With one missing, name it with its link and go on. Do the same where `hunk` is too old.

| Tool | Link |
|---|---|
| herdr | https://github.com/herdrdev/herdr/releases |
| wt (worktrunk) | https://github.com/max-sixty/worktrunk/releases |
| hunk | https://github.com/modem-dev/hunk/releases |
| gh | https://github.com/cli/cli/releases |
| git | https://git-scm.com/downloads |
| jq | https://jqlang.org/download/ |
| Claude Code | https://code.claude.com/docs/en/setup |
| Python | https://www.python.org/downloads/ |

## 2. Install

The `herdr` commands need herdr open.

Check first:

```bash
herdr plugin list --plugin workshop
readlink -f ~/.local/bin/workshop
ls ~/.config/worktrunk/hooks/worktree-setup
<clone>/install.sh --check
for skill in set-up-workshop workshop-config use-workshop; do
  cmp "<clone>/claude/skills/$skill/SKILL.md" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/$skill/SKILL.md"
done
```

Run no install of the full workbench while `hunk` or `jq` is missing, or `hunk` is old. A half done install then waits for the tool. A new user picks the plugin alone or gets the tool first.

Take the first line that fits:

- `--check` passes: the full workbench is in. Say so and go on.
- `workshop` links to the clone and `worktree-setup` is missing: the plugin alone is in. Say so and keep it that way. `--check` fails here, as it should. Where `cmp` prints a line, a skill is missing or differs from the clone. Say that a new copy overwrites any edits. Ask, then run the commands under Plugin alone again.
- `worktree-setup` is there and `--check` fails: an install stopped halfway, or the clone has newer commits. Show what `--check` lists. Ask, then run `./install.sh` again.
- Nothing is there: ask which way to install.

Either way, `~/.local/bin` must be on the `PATH`.

### Full workbench (the usual pick)

Run this in the clone and show what it lists. Then ask.

```bash
./install.sh --dry-run
```

On a yes:

```bash
./install.sh
./install.sh --check
herdr server reload-config
```

Where a step fails, use [If a step fails](https://github.com/artislismanis/herdr-workshop/blob/main/docs/reference/install.md#if-a-step-fails).

### Plugin alone

This adds the `workshop` command and the skills. It leaves the user's own setup of herdr, worktrunk and hunk as it is. Say what it lacks before they pick it:

- No setup hook for a new worktree. It gets no packages and no `.env`, so tests may fail.
- No `hunk-pr-notes` or `hunk-pr-push`. The user can't review a PR or post a review of it.
- With `hunk` missing or too old, reviews don't open in a pane. The user reads each draft PR on GitHub. An old `hunk` also gets a `FAIL` line at step 4.
- No timer files, so `workshop schedule` has nothing to turn on.
- No herdr keyboard shortcuts, `wt-open`, hunk settings or rule for Claude.
- No `annotate` plugin for herdr. A draft work item doesn't open beside the chat. Claude gives its path instead.

Tell them not to run `workshop update`, as it installs the full workbench. They update with `git pull` in the clone, then run the first block below again. Give them that block, as the pull alone doesn't update the skills.

Ask, then run this in the clone. It is safe to run again.

```bash
clone="$(pwd -P)"
claude="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
herdr plugin list --plugin workshop | grep -qF "[local:$clone/plugins/workshop]" || herdr plugin link "$clone/plugins/workshop"
mkdir -p "$HOME/.local/bin" "${XDG_STATE_HOME:-$HOME/.local/state}/workshop/runs"
ln -sfn "$clone/plugins/workshop/bin/workshop" "$HOME/.local/bin/workshop"
for skill in set-up-workshop workshop-config use-workshop; do
  mkdir -p "$claude/skills/$skill"
  cp "$clone/claude/skills/$skill/SKILL.md" "$claude/skills/$skill/SKILL.md"
done
```

Claude Code must trust the runs folder once. Ask the user to run this and accept. Then they type `/exit`.

```bash
cd "${XDG_STATE_HOME:-$HOME/.local/state}/workshop/runs" && claude
```

## 3. First repo

Check first: does the config file exist, and which repos does it name? It is `$WORKSHOP_CONFIG`, or else `~/.config/workshop/config.toml`.

- No file: ask which repo to start with.
- It names any repos: list them and go on. Add a repo when the user asks for one.

Have the `workshop-config` skill make each change to that file. Load it by name. Where it isn't listed, read `<clone>/claude/skills/workshop-config/SKILL.md` and follow it. This skill never writes the file.

Then ask the user to run `claude` once in the repo, accept folder trust and type `/exit`.

## 4. Doctor

Check first. This costs nothing:

```bash
workshop doctor --no-launch
```

For each `FAIL` line, give the line and its fix from [the doctor checks](https://github.com/artislismanis/herdr-workshop/blob/main/docs/how-to/troubleshooting.md#workshop-doctor-checks). Start no work item while a line fails. Run it again after the fix.

With the plugin alone, an `optional` `FAIL tool hunk` line is the one exception. Count doctor as passed when no other line fails.

With that line, doctor skips `gh login` and `herdr server`. Run `gh auth status` and `herdr workspace list` in their place. Where either one fails, start no work item.

Once doctor passes, look at `workshop status --json`. Where that lists a run, skip the rest of this step. If it lists none, ask before the full check. It starts a real agent and costs a little.

```bash
workshop doctor
```

## 5. First work item

Check first: `workshop status --json`. A run there means a work item has started. Say so and go to step 6.

Ask which small work item to start with.

For a GitHub issue, check its labels and the labels of the repo. `<folder>` is the path of the repo in the config. The first line gives the `<owner>/<name>` for the other two:

```bash
(cd <folder> && gh repo view --json nameWithOwner --jq .nameWithOwner)
gh issue view <number> --repo <owner>/<name> --json labels
gh label list --repo <owner>/<name>
```

Keep `--repo` on each `gh issue` and `gh label` command. Without it `gh` acts on the repo you are in, such as the clone.

By default a GitHub issue needs one size label and one risk label. The user's config can turn that off, and then there is nothing to add. Read the label names from that config. Failing that, read them from `plugins/workshop/config.example.toml` in the clone.

- Ask for the size, then for the risk.
- Where the repo lacks a label, ask before you run `gh label create <label> --repo <owner>/<name>`. Go on if it fails because the label is there.
- Ask, then run `gh issue edit <number> --repo <owner>/<name> --add-label <size>,<risk>`.

Then ask whether to start. On a yes, have the user run this in their own herdr pane:

```bash
workshop start <repo> <number>
```

Don't run it for them. Workshop refuses that command from a Claude session, unless the work item waits in the queue. Where the start fails, pass on the reason. Never add `--over-cap` for them.

## 6. Where to look

Check `workshop status --json` first and say where the work item stands. Ask nothing here. These show more:

```bash
workshop open-board
workshop status
workshop needs-you
workshop explain <repo>/<number>
```

The user can also ask Claude what needs them, which loads `use-workshop`. Point them to [how a work item moves](https://github.com/artislismanis/herdr-workshop/blob/main/docs/reference/workflow.md) and [troubleshooting](https://github.com/artislismanis/herdr-workshop/blob/main/docs/how-to/troubleshooting.md).
