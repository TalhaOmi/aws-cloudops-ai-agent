---
id: rb-db-connection-exhaustion
title: Database connection exhaustion (RDS/Aurora)
tags: [rds, aurora, postgres, mysql, connections, pool, max_connections, database]
---
# Database connection exhaustion (RDS/Aurora)

Symptoms: DatabaseConnections near max_connections, 'too many connections', application timeouts waiting on the pool.

## Steps
1. Confirm: CloudWatch DatabaseConnections vs the instance class limit; run `SELECT count(*), state FROM pg_stat_activity GROUP BY state;`.
2. Find leaks: look for many `idle in transaction` sessions and the application that owns them.
3. Mitigate: restart or scale down the leaking client; put RDS Proxy or PgBouncer in front of the database.
4. Tune: set pool max size per instance so that instances x pool <= max_connections minus headroom for admin.
5. Prevent: alarm at 80 percent of max_connections; add pool wait-time metric.

## Escalate
Page the owning team if customer impact persists 15 minutes after mitigation.
