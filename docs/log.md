# Log

## 2026-12-29

Added [choose how many runs go at once](how-to/choose-run-limits.md). It says how to set `max_active` and `max_load` from the new [`machine` event](reference/events.md#machine). The dashboard in [see delivery over time](how-to/see-delivery-over-time.md#how-much-can-a-machine-take) has a panel for it.

## 2026-12-28

Rewrote [Track Claude Code spend](how-to/track-claude-code-spend.md) for a dashboard of five questions, with a picture of it.

## 2026-12-27

Added [getting started](tutorials/getting-started.md), the first tutorial. It takes one small issue to a draft PR.

Added [move the saved files](how-to/move-saved-files.md), the steps of the one move to format 3. [Run files](reference/run-files.md) says how the files are after it.

Added [workshop alone](reference/install.md#workshop-alone). It says how to install, update and remove the plugin with no workbench. A table lists what you go without.

Added [config keys](reference/config.md), a page with each key of `config.toml` and its default. A test keeps it complete.

Rewrote [See delivery over time](how-to/see-delivery-over-time.md) for a dashboard of five questions, with a picture of it. The spend on that dashboard comes from the events of workshop. [See what to fix next](how-to/see-what-to-fix-next.md#spend-left-out-of-the-figures) names the one dashboard whose totals differ.

Added [prepare a work item](how-to/prepare-a-work-item.md). Added [split and stack work](how-to/split-and-stack.md) too.

Added two diagrams. One is of [how the tools fit together](reference/workflow.md#how-the-tools-fit-together). The other is in the root README, and follows a work item from pick to merge.

## 2026-12-26

Added [Controls](explanation/controls.md): one table of what workshop can and can't do on its own. Fixed a claim in [Safety](reference/safety.md#a-token-that-cant-act-as-you). The Principal and each Lead can still reach your own `gh` login.

Added [troubleshooting](how-to/troubleshooting.md), a how-to page for each stop and each `workshop doctor` failure.

Added [why workshop, and not a hosted agent](explanation/why-workshop.md). It sets workshop beside three hosted coding agents, and says what it lacks.

## 2026-12-25

Moved the reference parts of the root README into two pages. [Install](reference/install.md) holds the list of tools and what the install writes. It also says what to do if a step fails. [Set up Windows for herdr](how-to/windows-and-wsl.md) holds links and toasts. It also says how to keep Linux running and fix the active tab.

## 2026-12-19

Split the workshop README into [how-to](how-to/index.md) and [reference](reference/index.md) pages: seven how-to pages and ten reference pages, each section moved word for word under its own heading. The README keeps its intro, `Set up` and a table linking every page. Only the targets of links changed.

Moved the ten flat pages into the Diátaxis folders: [workflow](reference/workflow.md), [events](reference/events.md), [field stats](reference/field-stats.md) and [skill evals](reference/skill-evals.md) are reference, and [parallel parts](explanation/parallel-parts.md), [workstreams](explanation/workstreams.md), [memory](explanation/memory.md), [tool output](explanation/tool-output.md), [peak context](explanation/peak-context.md) and [code map](explanation/code-map.md) are explanation. Added frontmatter, an index for each folder and this log. Only links, frontmatter and the repeated title headings changed.
