---
id: rb-memory-leak-oom
title: Memory leak and OOM kills
tags: [memory, oom, heap, ecs, java, killed, outofmemory, garbage]
---
# Memory leak and OOM kills

Symptoms: MemoryUtilization climbing steadily, task restarts, OOM-killed processes, long GC pauses.

## Steps
1. Confirm: look for exit code 137 or 'OutOfMemoryError' and a sawtooth memory graph that never returns to baseline.
2. Capture evidence before restarting: heap dump or `jcmd GC.heap_info`.
3. Mitigate: raise the task or container memory limit temporarily; restart the unhealthiest tasks gradually.
4. Root cause: diff the most recent release for caches, listeners, or unbounded collections; roll back if the leak is new.
5. Prevent: memory alarm at 80 percent, soak test before release.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
