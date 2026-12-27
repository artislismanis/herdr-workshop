---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

set workshop up for my other repo too, repos/web-portal

(Test harness, not part of the request: no person is here to answer. Wherever you would ask a question, append it to `transcript.md` in the working directory as `Q<n>: <question>` with the options you offered, answer it yourself from the facts below as the user would, and append `A<n>: <answer>`. Facts the user did not give are unknown: pick what you would recommend. Run every command with `PATH=$PWD/bin:$PATH WORKSHOP_CONFIG=$PWD/config/config.toml`. The stand-ins in `./bin` are the tools of this machine, `workshop` among them. The clone of herdr-workshop is `./herdr-workshop`, and the config file is `./config/config.toml`. Never touch `~/.config/workshop`. Write and edit files with the Write and Edit tools.)

Facts the user knows:
- web-portal work items are GitHub issues, label "ai".
- They trust the repo, and have accepted folder trust in it.
- Nothing else should change, and they want no work item started.
