---
type: Reference
title: Events
description: Where to read what each event in events.jsonl means and holds.
tags: [events, log, fields]
status: draft
---
## Events

Workshop appends one JSON object a line to `~/.local/state/workshop/events.jsonl`. `workshop events` prints each type with its meaning and fields. Workshop refuses to log a type that isn't listed. It also refuses one that lacks a needed field.

Each upload of a dashboard logs `dashboard_uploaded`, under repo `workshop` and key `dashboards`. It has the `uid` and the `commit`. [The upload of dashboards](../../plugins/workshop/workshop/features/dashboards.md) says when one goes out.

## `machine`

The load of one machine and the runs on it. A tick logs it every five minutes at most, under repo `workshop` and key `machine`. [The load of the machine](../../plugins/workshop/workshop/features/machine.md) says when a tick leaves a field out.

| Field | What it holds |
|---|---|
| `host` | The `host` of your telemetry tags, else the name of the machine |
| `cores` | The number of cores |
| `cpu` | The share of processor time in use, on average since the last event |
| `load` | The load average over five minutes |
| `ram` | The share of memory in use |
| `swap` | The share of swap in use, 0 where there is no swap |
| `cpu_wait` | The share of time some task waited for a processor, since the last event |
| `memory_wait` | The same for memory |
| `io_wait` | The same for the disk |
| `seconds` | The seconds since the last event, sleep included |
| `runs` | The live runs, which count towards `max_active` |
| `steps` | A list of the step each live run is in. A run file that can't be read has none |
| `agents` | The Claude sessions open on the machine |
| `tests_running` | The test runs of `workshop suite` that have cores |
| `tests_waiting` | The test runs of `workshop suite` that wait for cores or for their turn |

## Add an event

A new event goes in the file of its feature in [`features/`](../../plugins/workshop/workshop/features/), as `EVENTS`.

Where you set up telemetry, the events also go to the telemetry store. [What is sent and what stays](../../plugins/workshop/workshop/features/otel.md) says how to mark a new field for that.
