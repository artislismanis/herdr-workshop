# A trial of a shorter start of the Principal chat

The brief, memory files and list of skills load again after each summary. This trial tests a shorter set of them. It is the second factor of [the trial of a lighter first-use hook](first_use_trial.md).

[Run an experiment](../../../../docs/how-to/run-an-experiment.md#a-shorter-start-of-the-principal-chat) says how to turn it on and read it.

## What loads again, and when

This is how Claude Code 2.1.358 loads each part.

| Part | When it loads | When a change by the start hook shows |
| --- | --- | --- |
| The brief, the rule files and the memory files | At each summary, `/clear` and new chat | At once |
| The list of skills | At each summary, `/clear` and new chat | At once in a new chat and after `/clear`. After a summary, one summary late |
| The skills of whole plugins | Only as a chat starts | At the next new chat |
| The text of each skill the chat has called | Whole, after each summary | Never |

At a summary, Claude Code builds the skill list and then runs the start hook. It reads the brief after the hook.

## The two versions

The versions take turns by stretch. A stretch is the part of a chat between two summaries. `today` has the brief, memory files and skill list you have with the trial off. Plugins are on or off for a whole chat, as under [Plugin skills](#plugin-skills).

`shorter` differs in three ways:

- It leaves out each file in [`agents_skip_memory`](agents_skip_memory.md).
- It hides your skills and those of Claude Code, with `user-invocable-only` in `skillOverrides`. You can still type a hidden name.
- It moves parts of the brief that serve one job into files. Each has a skill that points to it.

`shorter` never hides `say-less:prose` or your `prose_skill`. Nor does it hide `use-workshop`, `workflow-authoring` or the skills below. Hiding `workflow-authoring` costs more tokens than hiding all the others saves.

Workshop learns skill names from `~/.claude/skills` and from chats of the Principal. It can't hide a skill it can't name.

## Plugin skills

Plugins take turns by chat, at each new chat that the Principal tab opens. Every other one has each plugin of skills alone turned off. It never turns off a plugin with hooks, as a hook can be a guard. It keeps on a plugin with agents, commands or servers. It keeps on the plugin of your `prose_skill` too.

This turn is apart from `today` and `shorter`. A `today` stretch can run in a chat with plugins off. `workshop stats` has no row for plugins. Read [`plugins_out`](#the-event-for-a-stretch) in the events instead.

With the trial on, the start hook leaves the plugin settings alone. A resumed chat keeps the plugins it had. A new chat you start by hand has the plugins of the chat before it.

## The skills of the brief

Each job has a folder under `.claude/skills` in the folder of the Principal. The rules are in `rules.md` there. `SKILL.md` beside it holds no rule. Where the brief lists the skill, it says to read that file. It says to read it again after each summary. Elsewhere it says to read nothing.

A rule in `SKILL.md` would undo the saving. Claude Code adds the whole text of a called skill back after each summary. Of a file that the chat read, it adds back the name alone.

The short brief lists each job with the path of its file. The chat can then read the rules even where its skill list lacks the skill. `JOBS` in `short_start.py` lists the start of each line that moves.

| Skill | What moves | From |
| --- | --- | --- |
| `principal-open` | The steps as the chat opens | Drive delivery, Open the chat |
| `principal-steer` | A look at a run, how to steer it and how to fix a fault | Drive delivery, How to help |
| `principal-helpers` | How to start and watch a helper | Never build, Helper agents |
| `principal-fresh-chat` | How to start a fresh chat | Start a fresh chat |
| `principal-state` | Where the state and logs are | Where things are, How to help |
| `principal-cards` | How to show a decision | Decisions |
| `principal-evening` | The list for the night | Each evening |
| `principal-release` | The figures of `Measure:` steps | How to help |
| `principal-follow-ups` | How to bring follow-up work items | Follow-up work items |

A line that no job lists stays in the brief. Rules on merges, posts, denied commands, secrets and what needs your yes are never listed. A line that mixes such a rule with other text is not listed either.

Lead chats sit in folders inside that of the Principal. Their settings turn these skills off, with the trial on or off.

## Turns

[As in the first trial](first_use_trial.md#turns), a new chat takes the version after the last logged one. At a summary, the turn moves on even where the last stretch logged nothing. With both trials on, `today` and `shorter` each hold for two turns. A resumed chat keeps its version.

The start hook writes the brief, the job files and the local settings. It then waits 3 seconds, so that Claude Code loads the new files. It runs no program. It never opens, clears or restarts a chat.

A tab that opens a new chat gets the files before Claude starts.

## A summary writes the skill list of the next stretch

Claude Code has built the list by the time the hook runs at a summary. The hook then writes the list for the stretch after this one. It writes the brief and memory files for this one.

The new settings act at once, though the list in the chat stays. A call of a listed skill can then be refused. In a `today` stretch, that is a skill that `shorter` hides. In a `shorter` stretch, it is a job skill. For a job, the chat reads `rules.md` instead.

## The stretch after a first summary can go unlogged

In a new chat and after `/clear`, the hook writes the list for that same stretch. That list is still on disk at the first summary. The next brief can be for the other version.

Workshop then logs nothing for the stretch after that summary. With the first-use trial off, this happens each time.

The start hook runs at a resume too. It then writes the list for the next stretch. Where you resume the chat before its first summary, the next stretch counts.

## The settings and the saved brief

The trial adds and takes out its own entries in `.claude/settings.local.json`. A turn keeps your entries. Opening the tab writes that file anew, as it does with the trial off.

Where that file is missing or isn't valid JSON, the trial says so. It leaves the file and starts the chat as `today`.

`short-start.json` in the folder of the Principal holds the full brief. It also holds what the trial added and which skill list is on disk. The hook writes that brief to `CLAUDE.md`, so `short-start.json` must stay in that folder. [The deny list](../../../../docs/reference/safety.md#what-an-agent-is-kept-from) covers writes there by each agent. Its Bash rules are best-effort.

## The event for a stretch

The `principal_stretch` event has a `version` field. It names both trials, such as `today+shorter`. A stretch with no second word ran with this trial off. `plugins_out` says whether plugin skills were out of that chat. Where `first_use_off` is true, the figures of the first trial leave the stretch out.

Workshop logs a stretch only where it started with all three parts of its version. These are the brief, the memory files and the skill list. It reads them from the transcript, up to the first reply. A later list changes nothing. Any other stretch logs nothing. [Turns](#turns) says what comes next.

## In `workshop stats`

`workshop stats` sets `today` and `shorter` side by side, in their own table. `--json` has them under `short_start_trial`.

## Turn it off

Take `short_start_trial` out of `[principal]`, or set it to `false`. Your full brief and settings come back at the next summary or new chat. Workshop then removes the skills of the trial. After a summary, the skill list can stay short until the summary after it.
