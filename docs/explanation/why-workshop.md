---
type: Explanation
title: "Why workshop, and not a hosted agent"
description: "How workshop differs from hosted coding agents, what it lacks and when a hosted one suits you better."
tags: ["comparison"]
status: draft
---
# Why workshop, and not a hosted agent

Workshop runs Claude Code on your machine. It takes a work item to a draft PR. Pick a hosted agent if you want a web app.

## What is different

- You run it on your own machine and Claude plan. Some hosted tools can run locally too.
- It opens [draft PRs only](../reference/safety.md), and by default you merge them. You can let [workshop merge](../reference/operator.md) or [mark small ones ready](../reference/cost-and-trust.md).
- Size and risk pick a [profile](../reference/pipelines.md). It sets the tests, reviews, approvals and budget for a work item.
- A [throttle](../reference/safety.md) holds new work as you near your Claude limits.
- You drive it from the terminal, in [herdr](https://github.com/herdrdev/herdr). Work comes from [GitHub, Jira, Markdown or your own script](../reference/work-items.md).

Draft PRs alone do not set it apart, as hosted agents open them too. PRs from workshop go only to GitHub.

## What it lacks

- There is no hosted runner. Your machine has to stay on.
- There is no web app. You get a [board in the terminal](../reference/board.md) and optional [Grafana charts](../how-to/see-delivery-over-time.md).
- It serves one person on one machine.
- It runs Claude Code and no other agent.
- It needs [herdr, on Linux or WSL](../reference/install.md).

## Known limits

- Agents [do not run in the dev container of a repo](https://github.com/artislismanis/herdr-workshop/issues/702).
- You [cannot yet install it without the rest of the workbench](https://github.com/artislismanis/herdr-workshop/issues/621).
- You can give agents a token that [can do less than your login](../reference/safety.md#a-token-that-cant-act-as-you). It can still delete branches, tags and releases. It can merge where branch protection lets it. Over SSH, agents push with your key. A [trial of the token in a full run](https://github.com/artislismanis/herdr-workshop/issues/326) is still to do.

## How it compares

We read each linked page on 2026-12-26. These products change often, so check the page.

### GitHub Copilot cloud agent

- It runs in [a cloud sandbox, on GitHub Actions or in a custom environment](https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent).
- You can use it [on the GitHub website and in GitHub Mobile](https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent).
- The [models you get depend on your plan and policies](https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent).
- A [person must review and merge its draft PRs](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations). It cannot mark them ready.

### GitLab Duo Agent Platform

- Its Developer Flow [turns an issue into a draft merge request](https://docs.gitlab.com/user/project/merge_requests/developer/).
- The flow runs [on GitLab hosted runners or your own](https://docs.gitlab.com/user/project/merge_requests/developer/). With the CLI, it can run on your computer.
- You can [follow its sessions in GitLab](https://docs.gitlab.com/user/project/merge_requests/developer/) and choose its model.
- It [uses GitLab Credits](https://docs.gitlab.com/user/duo_agent_platform/).

### Devin

- You [sign up to a web app](https://docs.devin.ai/get-started/devin-intro). Devin for Terminal runs on your machine, and can hand off to the cloud.
- It takes work from [Linear, Jira, Slack, Teams or an API](https://docs.devin.ai/get-started/devin-intro).
- It offers [Claude and its own SWE models](https://docs.devin.ai/release-notes/overview).
- Admins can [make it open every PR as a draft](https://docs.devin.ai/release-notes/overview).

## Reasons to pick a hosted agent

Pick one for a team that shares it, or for code on GitLab. Workshop suits one person who uses Claude Code.
