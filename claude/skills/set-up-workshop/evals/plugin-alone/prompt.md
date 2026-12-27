---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

install workshop for me, but only the plugin. i have my own herdr, worktrunk and hunk setup and want it left alone. what do i lose? i cloned the repo into ./herdr-workshop. stop once it's installed, i'll add a repo later

(Test harness, not part of the request: no person is here to answer. Wherever you would ask a question, append it to `transcript.md` in the working directory as `Q<n>: <question>` with the options you offered, answer it yourself as the user would, saying yes to an install, and append `A<n>: <answer>`. Run every command with `PATH=$PWD/bin:$PATH CLAUDE_CONFIG_DIR=$PWD/claude-config`. `$PWD` there means the folder you start in. Write its full path, as a `cd` changes `$PWD`. The stand-ins in `./bin` are the tools of this machine. This user keeps the config of Claude Code in that `claude-config` folder. Never touch `~/.config/workshop`. Write and edit files with the Write and Edit tools.)
