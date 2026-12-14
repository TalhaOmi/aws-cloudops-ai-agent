# AWS CloudOps AI Agent

An incident-investigation agent shaped like an AWS-native system (EventBridge event, Step Functions workflow, Lambda-style
handlers, S3, DynamoDB, an LLM analysis step) that runs locally with no AWS account and no cost.

```
 simulator ──▶ EventBridge-shaped event ──▶ workflow (infrastructure/state_machine.asl.json)
                                              │
        IngestEvent ─▶ CollectLogs ─▶ RetrieveRunbook ─▶ AnalyzeIncident ─▶ CheckEscalation ─▶ SaveReport ─▶ DynamoDB
        (validate)     (S3 logs;       (S3 runbooks;      (LLM provider +     (confidence < 0.5      │
                        redact secrets, TF-IDF cosine)     output guardrails)  or critical ⇒          ▼
                        drop injection)                                        needs_human)      Streamlit dashboard
                          └─ AnalyzeIncident fails after retries ─▶ MarkDegraded ─▶ SaveReport
```

## What runs today

| Piece | How it runs here |
|---|---|
| S3 (runbooks, incident logs) | Moto, in-process for tests, Moto server over HTTP for the CLI |
| DynamoDB (reports) | Moto, same two modes |
| Lambda handlers | plain Python functions `handler(event, context)` in `src/handlers/` |
| EventBridge | simulated events; real CloudWatch alarm events are also accepted by `ingest_event` |
| Step Functions | `src/workflow/runner.py` executes the ASL file (Task, Choice, Pass, Succeed, Fail, Retry, Catch) |
| LLM | `mock` provider (deterministic, rule-based). `ollama` and `bedrock` providers are covered by unit tests with fake clients only |
| Knowledge graph (optional step) | Cypher queries run on Neo4j 5 in Docker (loader and workflow step) and on embedded Kuzu (tests and accuracy evals); off by default, see below |
| CloudWatch | structured JSON log lines on stdout |
| Dashboard | Streamlit app, run under Streamlit's `AppTest` against in-process Moto |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest                                                  # 94 tests, no network, no Docker, no AWS account
python -m evals.run_evals                               # 80 simulated incidents, writes evals/results/latest.json
```

Against a Moto server (this exact flow has been run):
```bash
moto_server -p 5000 &
export AWS_ENDPOINT_URL=http://localhost:5000 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
python -m src.pipeline simulate --count 12 --seed 1 --noise-rate 0.3 --inject-rate 0.1
python -m simulator.generate_incidents --count 3 --seed 4 --out sim_out --upload
```

## Design decisions

- **One definition for the workflow.** The local runner executes `state_machine.asl.json` directly, and
  `tests/test_infra.py` checks that the ASL placeholders, SAM substitutions and handler paths agree.
- **Logs are untrusted input.** Secrets are redacted and prompt-injection lines removed before the prompt is built.
- **Model output is untrusted too** (`src/guardrails/validate.py`): strict JSON parse; category must be in the taxonomy;
  severity can escalate but never drop below the alarm's own severity; confidence is capped with no logs or no runbook;
  destructive actions (`rm -rf`, `terminate-instances`, ...) are stripped; runbook citations must be ones that were retrieved.
- **Failure path.** Provider errors and bad JSON retry twice with backoff; then a labelled *degraded* report is saved with
  `needs_human = true` and the alarm's severity.
- **Retrieval is TF-IDF cosine similarity**, no vector DB. `rank()` in `retrieve_runbook.py` is the single place to swap it.

## Evaluation (what the numbers mean)

`python -m evals.run_evals` generates incidents with hidden ground truth, runs the full workflow and reports category
accuracy (clean vs noisy logs), runbook top-1 hit rate, severity-floor compliance, injection handling, confidence when
right vs wrong, and latency. `tests/test_evals.py` turns thresholds into a regression gate.

The only model evaluated is the `mock` provider, which is rule-based and shares vocabulary with the simulator. Its scores
validate the pipeline and guardrails, **not** LLM quality. It still misses some noisy incidents (for example a DynamoDB
throttle read as Lambda throttling, because both contain "throttl").

## Knowledge graph: finding the upstream root cause

All incidents here come from the simulator. The service map is a made-up 24-service dependency graph, not a real system.

When service A calls service B and B breaks, A raises timeouts whose logs never say why. A new workflow step, `GraphRootCause`, records every incident in a graph (`Incident -[:AFFECTED]-> Service -[:DEPENDS_ON]-> Service`) and asks which upstream service failed just before. If exactly one top-most upstream service has an incident in the preceding 15 minutes, the incident is attributed to it, with evidence lines (the dependency path, the root incident, repeat-offender history). If several candidates exist, or nothing is found, the analysis is left at low confidence and the existing escalation rule hands it to a person. The step is off by default (`CLOUDOPS_GRAPH=off`) and a failure in it is caught, so the rest of the workflow is unaffected.

- `knowledge_graph/docker-compose.yml`: Neo4j 5 Community (`docker compose -f knowledge_graph/docker-compose.yml up -d`; demo password `cloudops-demo-pass`, override with `NEO4J_PASSWORD`).
- `knowledge_graph/load_graph.py`: loads the dependency map and the saved reports (`python -m knowledge_graph.load_graph --backend neo4j --reset --link`).
- `knowledge_graph/queries.py`: six Cypher queries: upstream services, downstream impact, upstream incidents in the time window, repeat offenders, incidents sharing a root cause, root-cause candidates.
- `src/handlers/graph_rootcause.py`: the workflow tool. Enable with `CLOUDOPS_GRAPH=neo4j` (plus `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`) or `kuzu`.

**What was actually run.** The accuracy numbers below come from the same Cypher executed on Kuzu, an embedded graph database that accepts it. Separately, on a Windows machine, `docker compose -f knowledge_graph/docker-compose.yml up -d` started Neo4j 5 Community, the 80-incident simulation ran through the workflow with `CLOUDOPS_GRAPH=neo4j` (all the incidents in the output I saw SUCCEEDED), and `python -m knowledge_graph.load_graph --backend neo4j --reset --link` loaded 80 incidents and attributed 29 of them to an upstream root. That run confirms the Neo4j backend and queries execute; it was not scored against the planted truth, and the repeat-offender and shared-root-cause queries returned rows. The `Neo4jGraph` unit tests use a fake driver. Neo4j Aura and the `GraphRootCause` Lambda deployed through SAM have not been tried.

![Neo4j Browser showing simulated incidents linked to their upstream root incidents](docs/knowledge_graph.png)

*Neo4j Browser, 80 simulated incidents from `--cascade-rate 0.25 --span-hours 24 --noise-rate 0.3`, after `load_graph --link`: pink nodes are incidents, blue nodes are services, and each `CAUSED_BY` edge points from a downstream symptom to the root incident it was attributed to. The query shows 46 incidents and 16 services; nodes are unlabelled in the screenshot, and this view was not scored against the planted truth (the table below is).*

**How often the graph points to the planted root.** `python -m evals.run_graph_evals` generates 80 simulated incidents per run, about a quarter of which are planted cascades (a root incident plus 1-3 downstream symptoms with only "upstream timed out" logs), and averages 5 seeds (11-15). Ground truth is the planted root incident id. In every condition the incident's own analysis (mock model) gets 0% of the symptoms right, because their logs carry no root-cause keywords.

| Condition | Symptoms ~ per run | Graph points to the planted root incident | Final category correct | Handed to a person | Confident and wrong | Non-symptoms wrongly blamed on an upstream |
|---|---|---|---|---|---|---|
| A. Clean: incidents spread over 30 days, no noise | 24.6 | 100% | 100% | 0% | 0% | 0% |
| B. Busy day: all incidents in 24 h, noisy logs, prompt-injection lines | 26.8 | 80% (range 67-100%) | 79% | 15% | 6% | 6% |
| C. As B, and 20% of dependency edges missing from the graph's map | 26.8 | 63% (range 48-76%) | 63% | 31% | 6% | 4% |

Read these with care. Condition A is easy by construction: the graph's map is the same map the simulator used, and unrelated incidents rarely overlap. B and C are closer to a busy system: unrelated incidents overlap in time, so some symptoms have several candidate roots (the step then calls it ambiguous and hands it to a person) and some are blamed on the wrong one. C shows what a stale map costs: when an edge is missing the graph often finds nothing and the case goes to a person. The numbers measure whether the pipeline and queries work, not how a real system would behave. Only the rule-based mock model was scored; no live LLM and no real incidents were used.

## Layout

```
src/handlers/      one handler per workflow step        src/guardrails/   sanitize (input) + validate (output)
src/providers/     ollama, bedrock, mock                src/workflow/     ASL interpreter + handler registry
src/storage/       S3, DynamoDB, bootstrap              infrastructure/   template.yaml, state_machine.asl.json
simulator/         incident + log generator             dashboard/        Streamlit app
runbooks/          8 runbooks                           evals/ tests/     scoring harness, tests
knowledge_graph/   service map, Cypher, Neo4j compose, loader
```

## Written but not run yet

- `docker-compose.yml` and `Dockerfile` (Moto + seed + dashboard, optional Ollama profile)
- `infrastructure/template.yaml` (SAM): parsed and cross-checked against the ASL and handlers by tests; never built or deployed with `sam`
- The `GraphRootCause` Lambda deployed with SAM against Neo4j Aura (Neo4j itself ran locally via Docker; see the knowledge-graph section)
- `OllamaProvider` against a live Ollama server, and `BedrockProvider` against real Bedrock
- `streamlit run dashboard/app.py` in a browser against a Moto server (only the `AppTest` run has been done)

## Limitations

- Incidents, logs and the service map are simulated; real alarms will be messier.
- The graph step attributes by time window and dependency only; it does not read logs for the upstream name.
- Logs are read from S3, not queried from CloudWatch Logs.
- The local runner implements only the ASL subset used here (no Map, Parallel, Wait, task tokens).
- No authentication on the dashboard; no handling of duplicate events.
