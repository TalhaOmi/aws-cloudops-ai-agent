"""The six read queries, in the openCypher subset that both Neo4j 5 and Kuzu accept.

Graph model (all data SIMULATED):
  (:Service {name})-[:DEPENDS_ON]->(:Service)        A DEPENDS_ON B  =  A calls B, B is UPSTREAM of A
  (:Incident {id, ts, severity, category, confidence, needs_human, alarm, root_cause})-[:AFFECTED]->(:Service)
  (:Incident)-[:CAUSED_BY]->(:Incident)               written when the agent attributes a symptom to a root incident

`ts` is epoch seconds. $window and $slack are seconds: an upstream incident counts as "causal evidence" if it began
at most $window before this incident, or at most $slack after it (clock skew between alarms).

Hops are computed in their own MATCH on a path made only of DEPENDS_ON edges, so length(p) counts dependency hops
and nothing else.
"""

# 1. What does the failing service depend on? (its upstream services, up to 3 hops)
UPSTREAM_SERVICES = """
MATCH p = (s:Service {name: $service})-[:DEPENDS_ON*1..3]->(u:Service)
RETURN u.name AS service, min(length(p)) AS hops
ORDER BY hops, service
"""

# 2. Blast radius: which services depend on the failing one (downstream, up to 3 hops)?
DOWNSTREAM_IMPACT = """
MATCH p = (d:Service)-[:DEPENDS_ON*1..3]->(s:Service {name: $service})
RETURN d.name AS service, min(length(p)) AS hops
ORDER BY hops, service
"""

# 3. Evidence: incidents on this incident's upstream services that started shortly before it.
UPSTREAM_INCIDENTS = """
MATCH (i:Incident {id: $incident_id})-[:AFFECTED]->(s:Service)
MATCH p = (s)-[:DEPENDS_ON*1..3]->(u:Service)
MATCH (u)<-[:AFFECTED]-(j:Incident)
WHERE j.id <> i.id AND j.ts <= i.ts + $slack AND j.ts >= i.ts - $window
RETURN j.id AS incident_id, u.name AS service, min(length(p)) AS hops,
       j.category AS category, j.confidence AS confidence, j.ts AS ts, i.ts - j.ts AS lead_s
ORDER BY hops, ts
"""

# 4. Repeat offenders: a service with the same (known) root-cause category at least $min_count times.
REPEAT_OFFENDERS = """
MATCH (i:Incident)-[:AFFECTED]->(s:Service)
WHERE i.category <> 'unknown'
WITH s.name AS service, i.category AS category, count(i) AS n, min(i.ts) AS first_ts, max(i.ts) AS last_ts
WHERE n >= $min_count
RETURN service, category, n, first_ts, last_ts
ORDER BY n DESC, service
"""

# 5. Incidents that share a root cause: groups of incidents attributed (CAUSED_BY) to the same root incident.
SHARED_ROOT_CAUSE = """
MATCH (i:Incident)-[:CAUSED_BY]->(r:Incident)-[:AFFECTED]->(s:Service)
WITH r.id AS root_incident_id, s.name AS root_service, r.category AS root_category,
     count(i) AS symptoms, collect(i.id) AS symptom_ids
WHERE symptoms >= $min_symptoms
RETURN root_incident_id, root_service, root_category, symptoms, symptom_ids
ORDER BY symptoms DESC, root_incident_id
"""

# 6. Root-cause candidates: upstream incidents (query 3) that have no failing upstream incident of their own,
#    i.e. the top-most failing service on the path. One distinct service = a likely origin; several = ambiguous.
ROOT_CAUSE_CANDIDATES = """
MATCH (i:Incident {id: $incident_id})-[:AFFECTED]->(s:Service)
MATCH p = (s)-[:DEPENDS_ON*1..3]->(u:Service)
MATCH (u)<-[:AFFECTED]-(r:Incident)
WHERE r.id <> i.id AND r.ts <= i.ts + $slack AND r.ts >= i.ts - $window
  AND NOT EXISTS {
    MATCH (u)-[:DEPENDS_ON*1..3]->(v:Service)<-[:AFFECTED]-(r2:Incident)
    WHERE r2.id <> r.id AND r2.ts <= r.ts + $slack AND r2.ts >= r.ts - $window
  }
RETURN r.id AS incident_id, u.name AS service, min(length(p)) AS hops,
       r.category AS category, r.confidence AS confidence, r.ts AS ts, i.ts - r.ts AS lead_s
ORDER BY hops, confidence DESC, incident_id
"""

# ---- writes (also portable) ----
MERGE_SERVICE = "MERGE (s:Service {name: $name})"
LINK_DEPENDENCY = """
MATCH (a:Service {name: $service}), (b:Service {name: $depends_on})
MERGE (a)-[:DEPENDS_ON]->(b)
"""
MERGE_INCIDENT = """
MERGE (i:Incident {id: $id})
SET i.ts = $ts, i.severity = $severity, i.category = $category, i.confidence = $confidence,
    i.needs_human = $needs_human, i.alarm = $alarm, i.root_cause = $root_cause
"""
LINK_AFFECTED = """
MATCH (i:Incident {id: $id}), (s:Service {name: $service})
MERGE (i)-[:AFFECTED]->(s)
"""
LINK_CAUSE = """
MATCH (i:Incident {id: $symptom_id}), (r:Incident {id: $root_id})
MERGE (i)-[:CAUSED_BY]->(r)
"""
