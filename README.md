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

![Dashboard running against a Moto server](docs/dashboard.png)

*Dashboard with 24 simulated incidents. The first 12 were run through `localhost` (about 20 s each on Windows), the next 12
through `127.0.0.1` (much faster), so the p50/p95 latency tiles and the scatter chart show both groups. See "Use 127.0.0.1" below.*

## What runs today

| Piece | How it runs here |
|---|---|
| S3 (runbooks, incident logs) | Moto, in-process for tests, Moto server over HTTP for the CLI |
| DynamoDB (reports) | Moto, same two modes |
| Lambda handlers | plain Python functions `handler(event, context)` in `src/handlers/` |
| EventBridge | simulated events; real CloudWatch alarm events are also accepted by `ingest_event` |
| Step Functions | `src/workflow/runner.py` executes the ASL file (Task, Choice, Pass, Succeed, Fail, Retry, Catch) |
| LLM | `mock` provider (deterministic, rule-based). `ollama` and `bedrock` providers are covered by unit tests with fake clients only |
| CloudWatch | structured JSON log lines on stdout |
| Dashboard | Streamlit app: run in a browser against a Moto server (Windows), and under Streamlit's `AppTest` against in-process Moto |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest                                                  # 78 tests, no network, no Docker, no AWS account
python -m evals.run_evals                               # 80 simulated incidents, writes evals/results/latest.json
```

Against a Moto server and the dashboard (this flow has been run, on Linux and on Windows PowerShell):
```bash
# terminal 1
moto_server -H 127.0.0.1 -p 5000

# terminal 2
export AWS_ENDPOINT_URL=http://127.0.0.1:5000 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
python -m src.pipeline simulate --count 12 --seed 1 --noise-rate 0.3 --inject-rate 0.1
python -m simulator.generate_incidents --count 3 --seed 4 --out sim_out --upload
streamlit run dashboard/app.py          # http://localhost:8501, click Refresh after new runs
```
On Windows PowerShell set the variables with `$env:AWS_ENDPOINT_URL="http://127.0.0.1:5000"` (and the other three).

**Use `127.0.0.1`, not `localhost`.** On Windows, `localhost` made each incident take about 20 seconds (most likely a slow
name lookup per connection; the cause was not isolated); with `127.0.0.1` it dropped to a small fraction of that. The dashboard's latency tiles
include these local emulator round trips, not LLM time.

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

## Layout

```
src/handlers/      one handler per workflow step        src/guardrails/   sanitize (input) + validate (output)
src/providers/     ollama, bedrock, mock                src/workflow/     ASL interpreter + handler registry
src/storage/       S3, DynamoDB, bootstrap              infrastructure/   template.yaml, state_machine.asl.json
simulator/         incident + log generator             dashboard/        Streamlit app
runbooks/          8 runbooks                           evals/ tests/     scoring harness, 78 tests
```

## Written but not run yet

- `docker-compose.yml` and `Dockerfile` (Moto + seed + dashboard, optional Ollama profile)
- `infrastructure/template.yaml` (SAM): parsed and cross-checked against the ASL and handlers by tests; never built or deployed with `sam`
- `OllamaProvider` against a live Ollama server, and `BedrockProvider` against real Bedrock

## Limitations

- Incidents and logs are simulated; real alarms will be messier.
- Logs are read from S3, not queried from CloudWatch Logs.
- The local runner implements only the ASL subset used here (no Map, Parallel, Wait, task tokens).
- No authentication on the dashboard; no handling of duplicate events.
