---
id: rb-bad-deploy
title: Bad deployment causing 5xx spike
tags: [deploy, deployment, release, rollback, 5xx, regression, http, errors, alb]
---
# Bad deployment causing 5xx spike

Symptoms: 5xx rate jumps right after a deployment, new exception types in logs.

## Steps
1. Confirm: line up the 5xx graph with the deployment timestamp in CodeDeploy or the pipeline.
2. Mitigate first: roll back to the last known good version (CodeDeploy rollback or redeploy previous image tag).
3. Verify: error rate returns to baseline within 5 minutes of rollback.
4. Investigate: reproduce in staging with the failing request shape; read the stack trace in the new version.
5. Prevent: canary or linear traffic shifting with automatic rollback on alarm.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
