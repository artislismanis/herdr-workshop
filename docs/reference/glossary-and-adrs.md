---
type: Reference
title: "Glossary and ADRs"
description: "A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/explanation/adr/`."
tags: ["glossary", "adr"]
status: draft
---
## Glossary and ADRs

A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/explanation/adr/`. It's off by default:

```toml
[repos.my-repo]
decisions = true
```

These are not the standing decisions of `workflow.md`, which `workshop keep`, `workshop decisions` and the Operator use. The `decisions` key changes none of those.

- **Proposed.** The design talk, the M talk and its [draft](work-items.md#a-draft-instead-of-the-talk) read what's there, and propose new or changed terms and one ADR for each decision that will outlive the work item. Your yes to the playback, or your go on the draft, covers them. The requirements talk doesn't, and an S work item has no talk.
- **On the work item.** The agreed text is part of the Design section, under `Glossary and ADRs`. Workshop also keeps its own copy, in `adrs.json` in its state folder, and that copy is what the PR gets, so editing the work item afterwards changes nothing in the PR. A later design talk on the work item replaces it. A delivery that finds them in the work item's Design section but has no copy, such as one on another machine, stops before the builder starts. Copy the entry from that machine's `adrs.json` and retry, or check the text on the work item and retry, and the builder writes the files from it.
- **Committed.** Before the builder starts, workshop writes the files and commits them in the delivery's checkout, so they're reviewed with the code. It writes `docs/GLOSSARY.md`, new files directly under `docs/explanation/adr/` and a line for each in its `index.md`. It never writes through a link. Workshop leaves an ADR as it is if its name is already in that folder or in `docs/adr/`. It also leaves a glossary entry that changed on the base since the talk. It tells the builder to reconcile any that differ from the agreed text. Where a design is split, they go in the first PR, the work item that had the talk.
- **Read.** `tasks` gets the glossary and a list of the ADRs with their paths, and reads those that touch what it plans to change. `ai-review` gets the glossary and the ADRs whose paths overlap the change's files, and a change that contradicts one is a blocking finding. Neither step gets an ADR with `status: deprecated`. One with frontmatter that workshop can't read is listed for both, with a note that says so. Both steps read the glossary and the ADRs at the base branch, so a change can't rewrite what it's judged by. On a stack that's the base at the bottom, so an ADR not yet merged there isn't listed. A contradiction on its own is a `note` on the `trial` arm of a [trial with a prompt](../../plugins/workshop/workshop/features/trial.md).

## The glossary has one line for each term

```markdown
---
type: Glossary
title: "Glossary"
description: "The words this repo uses, and what each one means here."
status: stable
---

- **Term**: what it means, in a sentence or two
```

In a glossary that is already there, workshop adds new terms and updates changed ones. It leaves the other lines alone. If yours has no frontmatter, copy the lines above to its top, from the first `---` to the second. The docs lint of `repo-docs` wants a line for the glossary in `docs/index.md`. Add that by hand:

```markdown
* [Glossary](GLOSSARY.md) - The words this repo uses, and what each one means here.
```

## The talk proposes an ADR as a short block

The block has about 20 lines:

```markdown
# What was decided, as a title
Paths: the files, folders ending in `/`, or globs it applies to, separated by commas
Context: why it came up
Decision: what was chosen
Alternatives: what was dropped, and why
Consequences: what follows from it
```

A proposal out of shape, such as one with no `Paths:` line, one over 25 lines or one with a second heading, stops your yes before anything is written. The reason names it: fix it in the report, then retry.

## An ADR is a page with frontmatter

Workshop writes the block to `docs/explanation/adr/NNNN-short-name.md`. The number is one after the highest in that folder and `docs/adr/`:

```markdown
---
type: Decision
title: "What was decided"
description: "The text of the Decision, on one line."
status: stable
x-workshop-paths: ["src/widgets.py", "docs/", "*.toml"]
---

Context: why it came up

Decision: what was chosen

Alternatives: what was dropped, and why

Consequences: what follows from it
```

- `status` is `draft`, `stable` or `deprecated`. Only a deprecated ADR is left out of what `tasks` and `ai-review` read.
- The key `x-repo-docs-paths` works as `x-workshop-paths` does. Either takes a list on one line, or a `- path` line for each.
- YAML needs quotes round a path that starts with `*` or holds a bracket. It needs them round a title with a colon too. Workshop needs them round a path with a quote after a space, such as `docs/rock 'n roll/`.

Two deliveries in flight can take the same number. Git can then report a conflict in `index.md`. Keep both lines, and renumber one file and its line. Look for a number used twice even where git reports nothing.

## Deprecate an ADR when a new one replaces it

Do this in the PR that brings the new ADR. Workshop doesn't do it for you. In the frontmatter of the old one, change `status` and add `superseded_by`:

```yaml
status: deprecated
superseded_by: 0012-new-name.md
```

`ai-review` reads ADRs at the base branch, so the old one holds for this PR. The design you said yes to must say that it replaces the old decision. Without that, the review blocks the change.

## Move old ADRs by hand

An ADR in `docs/adr/` with a `# title` and a `Paths:` line in its body works as it is. To deprecate one where it is, put frontmatter with `status: deprecated` at its top. To move one:

1. Run `mkdir -p docs/explanation/adr`, then `git mv docs/adr/0001-name.md docs/explanation/adr/0001-name.md`. Keep the number.
2. Put the frontmatter above at the top. Take `title` and `x-workshop-paths` from the body, and copy the text of the Decision into `description`.
3. Take the `# title` and `Paths:` lines out of the body.
4. Add `* [title](0001-name.md) - description` to `docs/explanation/adr/index.md`.
5. Fix the links to the old path, then run the docs lint.
