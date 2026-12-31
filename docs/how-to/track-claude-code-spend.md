---
type: How-to
title: "Track Claude Code spend"
description: "Run a telemetry collector and Grafana in Docker, and point Claude Code on each machine at it, to see spend by day, group, work item and model."
tags: ["cost", "telemetry", "docker"]
status: draft
---
Claude Code's telemetry counts each request of each session. It keeps them after Claude Code deletes old transcripts. Workshop sends the spend of each day to the same place, for the dashboard. `telemetry/` in this repo runs a collector for it in Docker. Run it on any machine yours can reach: a home server, a NAS, or the one you work on.

## What runs

Two containers in one Compose project, `telemetry/compose.yaml`:

- **collector** (`otel/opentelemetry-collector-contrib`) takes Claude Code's data on port 4318 (OTLP over HTTP) and 4317 (gRPC). It writes every event to `data/claude-code-events.jsonl` and every metric to `data/claude-code-metrics.jsonl`, rotated at 50 MB and never deleted. These files are the full record.
- **lgtm** (`grafana/otel-lgtm`) is Grafana with Loki and Prometheus, fed by the collector. Grafana is on port 3000, and its data is in `lgtm/`.

## Start it

1. Copy `telemetry/` to the host, without any `data/`, `lgtm/` or `.env` from a test.
2. In that folder, create `data` and `lgtm`, then copy `.env.example` to `.env` and fill it in:
   - `PUID` and `PGID`: the user the collector runs as, from `id -u` and `id -g`. It must own `data`.
   - `GRAFANA_PASSWORD`: for Grafana's `admin` user. Grafana reads it on the first start only. Portainer and Compose read a `$` in a value as the start of a variable, so write `$$` or pick a password with none. To change it later, run this inside the `lgtm` container: `cd /otel-lgtm/grafana && GF_PATHS_DATA=/data/grafana/data ./bin/grafana cli --homepath /otel-lgtm/grafana admin reset-admin-password '<password>'`
3. Check that `docker compose version` gives Docker Compose 2.23.1 or later. An older version can't read the `configs` text in `compose.yaml`.
4. `docker compose up -d`. A host with a container GUI, such as a NAS's container manager, can create a project from the same folder instead.
5. Check: `http://<host>:3000` shows Grafana's login, and `docker compose logs collector` says "Everything is ready".
6. In Grafana, **Dashboards** → **New** → **Import**, and upload `claude-code-dashboard.json`. With [`[dashboards]`](../../plugins/workshop/workshop/features/dashboards.md) set up, the tick does this. Write no release step for a changed dashboard.

Keep ports 3000, 4317 and 4318 on your own network: no port forward, and a firewall rule that lets in only your LAN.

## Point Claude Code at it

On each machine, merge this into the `env` block of `~/.claude/settings.json`, with `<host>` the address of the collector and `<name>` a label for this machine:

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://<host>:4318",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative",
    "OTEL_RESOURCE_ATTRIBUTES": "host=<name>"
  }
}
```

Use one name per machine, made of letters, digits and dashes. It shows as `host` in Grafana. To set only the label, run this. It writes through a temp file, so the settings stay whole, and it adds `env` where there is none:

```bash
f=~/.claude/settings.json; jq --arg n "<name>" '.env.OTEL_RESOURCE_ATTRIBUTES = "host=" + $n' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
```

A `"CLAUDE_CODE_ENABLE_TELEMETRY": "0"` already in the same `env` block turns telemetry off, so remove it or set it to `1`.

Every session started after that sends its data, headless `claude -p` ones and workshop's agents included. Prompts, responses and commands aren't sent unless you turn on `OTEL_LOG_USER_PROMPTS` or the like; leave those off.

To check a machine, run `claude -p --model haiku "Reply with ok"`. Within a minute, a new line is in `data/claude-code-events.jsonl`. If nothing comes, `curl -s -o /dev/null -w "%{http_code}\n" http://<host>:4318/v1/logs` from that machine: any HTTP code means the collector is reachable, and a timeout means it isn't, such as from WSL that can't see the host.

## Tags

A run from a PR is a review, a reply, a CI fix or a conflict fix. Its work item is the one of the run that opened the PR. Else it is what GitHub says the PR closes. In a repo with Jira work items, workshop finds one only for a PR it opened.

`OTEL_RESOURCE_ATTRIBUTES` tags every request of a session. The `host` label above is one. Workshop adds these to each agent it starts, after any tags you set. Each one-shot call it makes carries `repo`, `work_item` and `step`:

- `repo` and `work_item`: the repo and the work item key. For a run from a PR, `work_item` holds the name of the run. Older data uses the label `ticket`. **Delivery over time** reads old and new data together.
- `cell`: the size cell of the run, such as `S-low`. A run from a PR takes the size and risk of its work item, for this tag alone. It is `none` or `no work item` where there is none to give.
- `round`: how often the work went back, from `0`. A step that sends work back adds one. So do your no at a gate and a rework from your-review. A person stepping in does not reset it. An agent that stays on across steps keeps the `round` it started with.
- `role`: `run` for an agent of a run. It is `principal` for the Principal, `lead` for each Lead and `operator` for the Operator.
- `step`: the step the agent runs. Once a draft reaches you, your own session in its worktree is tagged `step=your-review`.

The `host` variable at the top of the dashboard is multi-select, and All is the default. Pick one or more machines and every panel shows only those. All counts data with no `host` too, and a picked machine does not. The list fills from `host` as an index label in Loki, set in `telemetry/compose.yaml`. A host sends nothing under that label until new data arrives after a redeploy, so an old request has none.

## Read the page

The dashboard asks five questions, one panel each. The panels read the `spend_day` events of [workshop](#workshops-events). Their counting rules are in [the spend of each day](../../plugins/workshop/workshop/features/spend_day.md).

- **What did we spend, and is it more than the week before?** The spend of 7 UTC days. They end on the newest day logged by the machines you pick. Beside it is the change from the 7 days before. In both weeks, a day with no events counts as $0. Where all logging stops, the panel keeps showing the last week logged. The spend and the change stay the same in each range, with one exception. With fixed dates that end in the past, the panel has `No figure`.
- **What does the money go on?** A bar a day in six groups: `plan`, `build`, `review`, `Principal`, `own sessions` and `other`.
- **Which work items cost the most?** The ten with the most spend in the range, each with its repo. Spend with no work item is left out.
- **How much goes on doing work again?** The share of all spend in a day that went on work sent back. The Principal and your own sessions never count as rework, so they lower it.
- **Which models do we pay for?** A bar a day by family: `Fable`, `Opus`, `Sonnet`, `Haiku` and `Other`.

![The Claude Code usage dashboard, drawn from made-up figures](track-claude-code-spend.png)

## Read a bar

Each bar is one UTC day, with its date below it. In the two stacked charts, its height is all the spend of that day. The colours are the parts.

In a range that ends now, yesterday is the last bar. Today has an empty place, as it isn't logged yet. A day with no logged spend has an empty place too. A day that the range only partly takes in still counts in full.

## Gaps in the figures

- The totals can be more than 5% under the telemetry, as [some requests are missed](../../plugins/workshop/workshop/features/spend_day.md#gaps-in-the-figures).
- Workshop logs a day on the first tick at least an hour after it ends. Where a machine is off then, the day comes later. A machine that is behind makes recent days read low.
- A machine with no workshop logs no `spend_day` events. It is missing from the five question panels and **Spend by host**.
- The change from the week before is blank until the log goes back far enough. It must reach 13 or more days older than the newest day.
- A day logged over 30 days after the range ended is left out.

## Limits on the range

Pick a range of up to 30 days. Loki refuses a longer one, so the panels that follow your range show an error.

Loki also gives an error past 20,000 series from one query. Events don't count, as each query adds them up first.

In **Which work items cost the most?**, each work item of a repo is one series. That panel fails past 20,000 of them in a range. To fix it, raise `max_query_series` in `telemetry/compose.yaml`. Then [recreate the containers](#change-the-set-up).

## The detail row

**Detail by step, model and host** is closed when the dashboard opens. It has three tables, each sorted by spend.

- **Spend by step** reads the counters of Claude Code in Prometheus, which drops them after 15 days.
- **Spend by model** reads the same counters. They count the spend of an advisor under the model of the advisor.
- **Spend by host** reads the `spend_day` events, so it goes back as far as the bars.

The first two tables can add up to more than the bars, as the counters have requests that the transcripts miss. They also count a session in full, though it began before the range. In **Spend by step**, spend with no `step` gets one of these names:

- `principal`: the Principal or a helper agent of it.
- `lead`: a Lead or a helper agent of it.
- `operator`: the Operator.
- `own session`: a session with no workshop tags, such as one you open in your own checkout.
- `one-shot`: a single call workshop made, with no role, size or round.
- `untagged`: a workshop agent with no `step` tag.

## Workshop's events

Each tick also sends workshop's events to the same place, under the service name `workshop`. [What is sent and what stays](../../plugins/workshop/workshop/features/otel.md) has the detail. To chart them by day, [import the delivery dashboard](see-delivery-over-time.md). To send the events from before telemetry was on, do these in order:

1. [Replace the compose file and recreate the containers](#change-the-set-up). Loki drops old records without this, and still answers that it took them.
2. On each machine with a workshop, run `workshop send-past` once.

Each machine also logs [the spend of each day](../../plugins/workshop/workshop/features/spend_day.md). Run `workshop fill-spend` once on each to fill in past days. The five panels are empty until these events arrive.

## Behind HTTPS with a private CA

Put the collector behind a reverse proxy that serves HTTPS on a certificate from your own CA. On each machine, make the endpoint `https://` and add the root certificate of that CA, in PEM, to the same `env` block:

```json
"OTEL_EXPORTER_OTLP_ENDPOINT": "https://<host>:4318",
"NODE_EXTRA_CA_CERTS": "/path/to/root-ca.pem"
```

`NODE_EXTRA_CA_CERTS` works from the `env` block, with no need to set it in the shell.

## Ask for a token

This is optional. Without it, any machine that reaches the ports can send data. Edit the `collector` config in `compose.yaml` on the telemetry machine. Add the extension, name it under both ports and list it under `service`. Both ports need it, or the one left out stays open:

```yaml
extensions:
  bearertokenauth:
    token: <token>

receivers:
  otlp:
    protocols:
      http:
        endpoint: 0.0.0.0:4318
        auth:
          authenticator: bearertokenauth
      grpc:
        endpoint: 0.0.0.0:4317
        auth:
          authenticator: bearertokenauth

service:
  extensions: [bearertokenauth]
```

In `compose.yaml`, write `$$` for each `$` in the token. On each machine, keep the single `$`.

Keep the rest of the file as it is, and run `docker compose up -d --force-recreate collector`. Then add this to the `env` block on each machine, with the same token:

```json
"OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer <token>"
```

Machines without the header are refused, so set it on every machine first.

## What's in the data

Each `api_request` event has the model, effort, cost in USD, input and output tokens, cache reads, 5-minute and 1-hour cache writes, duration and session id. Events also carry your account's email and organisation id, so keep the files private.

The tables by step and model read the counters in Prometheus. They take the highest value of each session, with `max_over_time`. A short session can send its counter once, and `increase()` reads that as no spend.

## Read it from a script

A script or a Claude session can query the data with a read-only Grafana service account. Nothing is clicked through.

1. In Grafana, as `admin`, go to **Administration** → **Users and access** → **Service accounts** and add one with the `Viewer` role.
2. Add a token to it and set an expiry. Pick a short one, and make a new token when it ends.
3. Save the token to a private file. `read -rs` hides what you paste, and the file is only for you:

```bash
mkdir -p ~/.config/grafana && umask 077
printf 'Grafana token: '; read -rs t; echo
printf 'Authorization: Bearer %s\n' "$t" > ~/.config/grafana/auth
chmod 600 ~/.config/grafana/auth; unset t
```

The commands below read the file with `-H @file`. That keeps the token off the screen and out of `ps`.

Spend by `step` and `model`. An instant query on the raw counter sees only sessions from the last five minutes. `max_over_time` reads each series over the range, so the sum is spend for the period:

```bash
curl -s --cacert /path/to/root-ca.pem -H @$HOME/.config/grafana/auth -G \
  "https://<host>:3000/api/datasources/proxy/uid/prometheus/api/v1/query" \
  --data-urlencode 'query=sum by (step, model) (max_over_time(claude_code_cost_usage_USD_total[30d]))'
```

Events by `event_name`, from Loki:

```bash
curl -s --cacert /path/to/root-ca.pem -H @$HOME/.config/grafana/auth -G \
  "https://<host>:3000/api/datasources/proxy/uid/loki/loki/api/v1/query" \
  --data-urlencode 'query=sum by (event_name) (count_over_time({service_name="claude-code"}[30d]))'
```

`--cacert` is for Grafana behind HTTPS on a private CA. Grafana on port 3000 serves plain HTTP, so there use `http://<host>:3000` and drop `--cacert`. The data source uids are `prometheus` and `loki`. To list them, run `curl -s -H @$HOME/.config/grafana/auth http://<host>:3000/api/datasources`.

The `Viewer` role reads everything in both data sources. That includes prompts, where `OTEL_LOG_USER_PROMPTS` is on. It also includes the email and organisation id on each event and data point. Treat the token like the data files.

## Change the set-up

The settings of Loki, Grafana and the collector are in `telemetry/compose.yaml`. The dashboards are separate files. With [`[dashboards]`](../../plugins/workshop/workshop/features/dashboards.md) set up, the tick uploads each change. Without the table, import a changed one again.

1. Keep a copy of the old `compose.yaml` on the telemetry machine.
2. Replace `compose.yaml` there with the new file.
3. Add your own edits again, such as [a token](#ask-for-a-token). Without it, any machine can send data.
4. Run `docker compose up -d --force-recreate` there. A restart keeps the old settings.

Your data stays in `data/` and `lgtm/` through this.

## Upkeep

- The images are pinned. To update, change their tags in `compose.yaml` and run `docker compose up -d`.
- The JSONL files grow without limit, at about 1 KB a request.
- Loki keeps history as the image's defaults say. If Grafana loses it, the JSONL files still have every request.
