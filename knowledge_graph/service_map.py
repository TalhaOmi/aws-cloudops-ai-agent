"""The service dependency map (SIMULATED) and small helpers shared by the simulator and the graph loader."""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("service_dependencies.json")


def load_service_map(path: str | Path | None = None) -> dict[str, list[str]]:
    data = json.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))["depends_on"]
    smap = {k: list(v) for k, v in data.items()}
    validate(smap)
    return smap


def validate(smap: dict[str, list[str]]) -> None:
    """Every referenced service must be declared, and the graph must be acyclic."""
    for svc, deps in smap.items():
        for d in deps:
            if d not in smap:
                raise ValueError(f"{svc} depends on undeclared service {d}")
    state: dict[str, int] = {}

    def visit(n: str) -> None:
        if state.get(n) == 1:
            raise ValueError(f"dependency cycle through {n}")
        if state.get(n) == 2:
            return
        state[n] = 1
        for d in smap[n]:
            visit(d)
        state[n] = 2

    for n in smap:
        visit(n)


def dependents(smap: dict[str, list[str]], service: str, max_hops: int = 3) -> dict[str, int]:
    """Services that (transitively) call `service`, with their hop distance."""
    rev: dict[str, list[str]] = {s: [] for s in smap}
    for s, deps in smap.items():
        for d in deps:
            rev[d].append(s)
    out: dict[str, int] = {}
    q = deque([(service, 0)])
    while q:
        n, h = q.popleft()
        if h == max_hops:
            continue
        for m in rev.get(n, []):
            if m not in out:
                out[m] = h + 1
                q.append((m, h + 1))
    return out


def shortest_path(smap: dict[str, list[str]], src: str, dst: str) -> list[str] | None:
    """Shortest call path src -> ... -> dst following 'depends on' edges."""
    q = deque([[src]])
    seen = {src}
    while q:
        path = q.popleft()
        if path[-1] == dst:
            return path
        for d in smap.get(path[-1], []):
            if d not in seen:
                seen.add(d)
                q.append(path + [d])
    return None


def drop_edges(smap: dict[str, list[str]], fraction: float, seed: int) -> dict[str, list[str]]:
    """A copy with a random fraction of edges removed: models an out-of-date or incomplete service map."""
    import random

    rng = random.Random(seed)
    edges = sorted((s, d) for s, ds in smap.items() for d in ds)
    gone = set(rng.sample(edges, int(round(len(edges) * fraction))))
    return {s: [d for d in ds if (s, d) not in gone] for s, ds in smap.items()}
