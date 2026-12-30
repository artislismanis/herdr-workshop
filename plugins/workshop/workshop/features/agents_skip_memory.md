## Memory files that agents leave out

Claude Code loads your memory files into each agent. That includes `~/.claude/CLAUDE.md` and what it imports with `@`. List the files that agents of a run have no use for:

```toml
agents_skip_memory = ["~/MASTER_PROMPT.md"]
```

Each entry is a full path or starts with `~/`. It is a top-level key. Leaving a file out also leaves out what it imports with `@`.

Each agent of a run gets the list as `claudeMdExcludes`. Workshop also writes it to the local settings of the worktree. A resumed agent reads it there. Workshop keeps your own entries. It drops its own when it hands the worktree to you.

The Principal chat, lead chats and `workshop talk` load every file. [A trial](short_start.md) can leave the files on the list out of the Principal chat. A talk in the worktree of a run skips the local settings. Workshop passes it what it wrote there, less the files on the list. Claude Code then skips `CLAUDE.local.md` too, so workshop asks the talk to read it.

You can open a session by hand in that worktree. Before the handover, it leaves the files out.

`workshop doctor` runs `claude -p /context` from your home folder, at no model cost. It fails in three cases:

- A file on the list is gone.
- A file on the list still loads.
- The command gives no report.
