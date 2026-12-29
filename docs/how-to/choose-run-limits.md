---
type: How-to
title: "Choose how many runs go at once"
description: "Set max_active and max_load for a machine from two weeks of its load figures, and check the change."
tags: ["config", "telemetry", "load"]
status: draft
---
Set `max_active` and `max_load` from two weeks of figures. Do it for each machine on its own. Workshop changes neither by itself.

The figures are in [the `machine` events](../reference/events.md#machine), which a tick logs at most every five minutes.

## Look at the panel

Open **Runs and load on $host** on [the delivery dashboard](see-delivery-over-time.md#how-much-can-a-machine-take), over the last 14 days.

- Find the waits at one or two live runs. That is normal for this machine.
- Find the count of live runs where a wait climbs well above that.
- A wait for memory or disk hurts more than one for a processor.

## Put the figures side by side

On the machine, run this. It needs `jq`. It reads the events from `since` on, here the last 14 days.

```bash
since=$(date -u -d '14 days ago' +%F)
jq -rs --arg since "$since" 'def mid(f): map(f | values) | sort | .[length / 2 | floor];
  ["runs", "events", "cpu", "cpu_wait", "memory_wait", "io_wait", "load", "swap"],
  (map(select(.type == "machine" and .at >= $since)) | group_by(.runs)[]
    | [.[0].runs, length, mid(.cpu), mid(.cpu_wait), mid(.memory_wait), mid(.io_wait), mid(.load), mid(.swap)])
  | @tsv' ~/.local/state/workshop/events.jsonl
```

Each row is one count of live runs, with the middle value of each figure. A row with few events says little.

## Check that runs slow down

A wait matters where it makes the work slower. This lists the minutes of each `build` and `qa`, with the time each began.

```bash
jq -rs --arg since "$since" 'map(select(.type == "step" and .at >= $since and (.step == "build" or .step == "qa")))
  | group_by([.repo, .key, .step])[] | . as $e
  | range(1; length) | select($e[.].state == "done" and $e[. - 1].state == "running")
  | [$e[.].step, $e[. - 1].at, ((($e[.].at | fromdate) - ($e[. - 1].at | fromdate)) / 60 | floor)]
  | @tsv' ~/.local/state/workshop/events.jsonl
```

`qa` logs no minutes of its own, so the command takes each step from its start to its end. Set them against the panel at the same times. Waits for a full test suite are in those minutes too.

## Set the limits

| Setting | The figure that backs it |
|---|---|
| `max_active` | The highest count of live runs where the waits and the minutes stay near normal |
| `max_load` | The `load` at that count, rounded up to a whole number |

No new work starts while the load over the last minute is above `max_load`. The table gives five minutes, so round up to leave room for a short peak. A value of `0` turns it off.

Put both in `~/.config/workshop/config.toml`:

```toml
max_active = 3
max_load = 12
```

## Check the change

Wait two weeks. Set `since` to the day of the change, such as `since=2027-01-15`. Run both commands without their first `since=` line, and open the panel.

The change works where waits and minutes stay near normal. Where they climbed, lower `max_active` by one.
