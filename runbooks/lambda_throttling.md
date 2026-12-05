---
id: rb-lambda-throttling
title: Lambda throttling and concurrency limits
tags: [lambda, throttles, concurrency, reservedconcurrency, 429, toomanyrequests]
---
# Lambda throttling and concurrency limits

Symptoms: Throttles metric above zero, 429 TooManyRequestsException, invocations dropped or retried.

## Steps
1. Confirm: compare ConcurrentExecutions with the account limit and the function's reserved concurrency.
2. Find the noisy neighbour: a function without reserved concurrency can consume the account pool.
3. Mitigate: raise reserved concurrency for the critical function, or request a Service Quotas increase.
4. Smooth the load: put SQS in front of asynchronous invocations; use provisioned concurrency for latency-sensitive paths.
5. Prevent: alarm on Throttles and on ConcurrentExecutions at 80 percent of the limit.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
