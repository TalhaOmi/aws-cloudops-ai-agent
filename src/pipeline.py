"""Local entrypoint: runs the deployed ASL definition against the local handlers.

  python -m src.pipeline bootstrap
  python -m src.pipeline simulate --count 10 --seed 1
  python -m src.pipeline run-event event.json
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .workflow import LocalStateMachine
from .workflow.registry import resolve

ASL_PATH = Path(__file__).resolve().parents[1] / "infrastructure" / "state_machine.asl.json"


def load_definition(path: Path = ASL_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_local_credentials() -> None:
    """Moto accepts any credentials; avoid botocore failing on a machine that has none."""
    if os.environ.get("AWS_ENDPOINT_URL"):
        os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
        os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")


def run_incident(event: dict, sleep=None) -> dict:
    machine = LocalStateMachine(load_definition(), resolve, **({"sleep": sleep} if sleep else {}))
    return machine.run(event)


def simulate(count: int, seed: int = 0, inject_rate: float = 0.0, noise_rate: float = 0.0, sleep=None,
             cascade_rate: float = 0.0, span_hours: float | None = None) -> list[dict]:
    from simulator.generate_incidents import generate, upload_logs

    incidents = generate(count, seed=seed, inject_rate=inject_rate, noise_rate=noise_rate,
                         cascade_rate=cascade_rate, span_hours=span_hours)
    if cascade_rate > 0 or span_hours is not None:  # the graph step needs events in time order, like a live stream
        incidents = sorted(incidents, key=lambda i: i.event["time"])
    upload_logs(incidents)
    results = []
    for inc in incidents:
        res = run_incident(inc.event, sleep=sleep)
        res["truth"] = inc.truth
        results.append(res)
    return results


def main(argv: list[str] | None = None) -> None:
    ensure_local_credentials()
    ap = argparse.ArgumentParser(prog="cloudops")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bootstrap", help="create buckets/table and upload runbooks")
    sp = sub.add_parser("simulate", help="generate incidents and investigate them")
    sp.add_argument("--count", type=int, default=5)
    sp.add_argument("--seed", type=int, default=0)
    sp.add_argument("--inject-rate", type=float, default=0.0)
    sp.add_argument("--noise-rate", type=float, default=0.0)
    sp.add_argument("--cascade-rate", type=float, default=0.0, help="plant root incidents with downstream symptoms (simulated)")
    sp.add_argument("--span-hours", type=float, default=None, help="squeeze incident times into this many hours")
    rp = sub.add_parser("run-event", help="investigate one EventBridge event from a JSON file")
    rp.add_argument("path")
    args = ap.parse_args(argv)

    if args.cmd == "bootstrap":
        from .storage.bootstrap import bootstrap

        print(json.dumps(bootstrap()))
    elif args.cmd == "simulate":
        from .storage.bootstrap import bootstrap

        bootstrap()
        for r in simulate(args.count, args.seed, args.inject_rate, args.noise_rate, cascade_rate=args.cascade_rate, span_hours=args.span_hours):
            rep = r["output"].get("analysis", {})
            print(f"{r['status']:9} {r['truth']['category']:26} -> {rep.get('category','-'):26} "
                  f"conf={rep.get('confidence','-')} sev={rep.get('severity','-')} {r['duration_ms']}ms")
    elif args.cmd == "run-event":
        res = run_incident(json.loads(Path(args.path).read_text()))
        print(json.dumps(res["output"].get("analysis", res), indent=2, default=str))


if __name__ == "__main__":
    main()
