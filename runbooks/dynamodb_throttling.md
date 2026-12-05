---
id: rb-dynamodb-throttling
title: DynamoDB throttling
tags: [dynamodb, throttle, throttling, capacity, partition, provisionedthroughput, writes, hot]
---
# DynamoDB throttling

Symptoms: ProvisionedThroughputExceededException, WriteThrottleEvents or ReadThrottleEvents above zero.

## Steps
1. Confirm: compare ConsumedWriteCapacityUnits with provisioned capacity; check ThrottledRequests per table and index.
2. Hot partition check: Contributor Insights shows the most-accessed keys.
3. Mitigate: switch the table to on-demand, or raise provisioned capacity and autoscaling max.
4. Client side: ensure exponential backoff with jitter; batch writes.
5. Prevent: redesign hot keys (write sharding), alarm on throttle events.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
