"""Measure matching methods on a labelled case file (see ``matching/evaluation.py``).

    python -m findback_backend.tools.evaluate_matching evaluation/matching/dev.json \\
        --methods rule,ai,hybrid --ollama-model qwen2.5:1.5b --out report.json

* ``rule``: "Compare details (no AI)", ``simple_matches``.
* ``ai``: the earlier whole-list AI ranking (``rank_matches``), kept as the baseline.
* ``hybrid``: what the app's "Find possible matches" runs (``ai.hybrid``).

The AI methods use a local Ollama only: no cloud provider is built, so nothing leaves the
computer. They use the app's own call pool and deadline, so a timeout here is a timeout in
the app. ``rule`` needs no model. Each report names the case file (with its SHA-256), the
model and the settings that produced it.
"""

import argparse
import datetime
import hashlib
import json
import platform
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from findback_backend.ai.hybrid import hybrid_matches
from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.providers.base import AIUnavailableError, LocalProvider
from findback_backend.ai.providers.ollama import OllamaProvider
from findback_backend.ai.router import AIProviders, AIRouters
from findback_backend.ai.tasks.match_rank import rank_matches
from findback_backend.domain.clock import SystemClock
from findback_backend.domain.models import Item
from findback_backend.matching.evaluation import (
    CaseError,
    CaseSet,
    Method,
    Outcome,
    parse_cases,
    per_query,
    run,
    score,
)
from findback_backend.matching.simple import simple_matches

METHODS: Final = ("rule", "ai", "hybrid")
AI_METHODS: Final = frozenset({"ai", "hybrid"})
DEFAULT_OLLAMA_URL: Final = "http://127.0.0.1:11434"


def _methods(text: str) -> tuple[str, ...]:
    chosen = tuple(name.strip() for name in text.split(",") if name.strip())
    unknown = [name for name in chosen if name not in METHODS]
    if not chosen or unknown:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(METHODS)}")
    return chosen


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cases", type=Path, help="labelled case file (JSON)")
    parser.add_argument("--methods", type=_methods, default=("rule",))
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--ollama-model", default=None, help="needed for ai and hybrid")
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def _timed(call: Callable[[], tuple[str, ...]]) -> Outcome:
    started = time.perf_counter()
    try:
        listed = call()
    except AIUnavailableError:
        return Outcome((), (time.perf_counter() - started) * 1000, failed=True)
    return Outcome(listed, (time.perf_counter() - started) * 1000)


def rule_method(source: Item, candidates: Sequence[Item]) -> Outcome:
    return _timed(lambda: tuple(m.item_id for m in simple_matches(source, candidates)))


def ai_method(ai: AIRouters) -> Method:
    def method(source: Item, candidates: Sequence[Item]) -> Outcome:
        return _timed(
            lambda: tuple(m.item_id for m in rank_matches(ai, source, candidates).matches)
        )

    return method


def hybrid_method(ai: AIRouters) -> Method:
    def method(source: Item, candidates: Sequence[Item]) -> Outcome:
        return _timed(
            lambda: tuple(m.item_id for m in hybrid_matches(ai, source, candidates).matches)
        )

    return method


def routers(local: LocalProvider) -> AIRouters:
    """Local only: no cloud provider exists, and the cloud cap is zero."""
    return AIRouters(AIProviders(local=local, cloud=None), AICallPool(), DailyCap(0, SystemClock()))


def _measure(
    cases: CaseSet, methods: Sequence[str], ai: AIRouters | None
) -> dict[str, dict[str, Any]]:
    results = {}
    for name in methods:
        method: Method
        if name == "rule":
            method = rule_method
        else:
            assert ai is not None  # noqa: S101 (needs_ai built it)
            method = ai_method(ai) if name == "ai" else hybrid_method(ai)
        outcomes = run(cases, method)
        results[name] = {"metrics": score(cases, outcomes), "perQuery": per_query(cases, outcomes)}
    return results


def evaluate(
    argv: Sequence[str] | None = None, *, local: LocalProvider | None = None
) -> dict[str, Any]:
    """Run every chosen method and return the report. Raises ``CaseError``."""
    args = _arguments(argv)
    data = args.cases.read_bytes()
    cases = parse_cases(data.decode("utf-8"))
    needs_ai = bool(AI_METHODS & set(args.methods))
    own: OllamaProvider | None = None  # built here, so closed here
    if needs_ai and local is None:
        if not args.ollama_model:
            raise CaseError("ai and hybrid need --ollama-model")
        own = local = OllamaProvider(
            args.ollama_url, text_model=args.ollama_model, vision_model=None
        )
    try:
        results = _measure(cases, args.methods, routers(local) if local is not None else None)
    finally:
        if own is not None:
            own.close()
    return {
        "measuredAt": datetime.datetime.now(tz=datetime.UTC).isoformat(timespec="seconds"),
        "cases": {
            "file": args.cases.name,
            "name": cases.name,
            "version": cases.version,
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        "model": args.ollama_model if needs_ai else None,
        "environment": {"python": platform.python_version(), "machine": platform.machine()},
        "results": results,
    }


def main(argv: Sequence[str] | None = None, *, local: LocalProvider | None = None) -> int:
    try:
        report = evaluate(argv, local=local)
    except (CaseError, OSError, UnicodeDecodeError, ValueError) as error:
        print(f"evaluation stopped: {error}", file=sys.stderr)
        return 1
    out = _arguments(argv).out
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, result in report["results"].items():
        m = result["metrics"]
        print(
            f"{name:7s} R@1 {m['recallAt']['1']} R@3 {m['recallAt']['3']} MRR {m['mrr']} "
            f"precision {m['listedPrecision']} FPR {m['falsePositiveRate']} "
            f"false alarms {m['falseAlarmRate']} failures {m['failures']} "
            f"latency {m['latencyMs']['mean']} ms"
        )
    print(f"report written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
