---
id: rb-iam-access-denied
title: IAM AccessDenied after permission change
tags: [iam, accessdenied, denied, permission, policy, role, assumerole, s3, forbidden, 403]
---
# IAM AccessDenied after permission change

Symptoms: 403 AccessDenied or 'not authorized to perform' for a call that used to work, usually after a policy change.

## Steps
1. Confirm: find the denied call in CloudTrail (errorCode AccessDenied) and note the principal and action.
2. Diagnose: use the IAM policy simulator; check for explicit Deny in bucket policies, SCPs, or permission boundaries.
3. Mitigate: restore the previous policy version (IAM keeps up to five) rather than adding broad wildcard permissions.
4. Verify: re-run the failing call as the same role.
5. Prevent: review IAM changes in CI with policy validation; alarm on spikes of AccessDenied.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
