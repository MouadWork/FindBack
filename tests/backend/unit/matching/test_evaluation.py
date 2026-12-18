"""The matching evaluation: case files, metrics and the command-line tool (offline)."""

import hashlib
import json
import runpy
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from findback_backend.ai.providers.ollama import OllamaProvider
from findback_backend.ai.sensitivity import AIRequest
from findback_backend.domain.models import Item
from findback_backend.matching.evaluation import (
    CaseError,
    CaseSet,
    Outcome,
    parse_cases,
    per_query,
    run,
    score,
)
from findback_backend.tools import evaluate_matching
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType
from tests.fakes.ai import DOWN, FakeLocal, text_of

REPO = Path(__file__).resolve().parents[4]


def post(item_id: str, **fields: Any) -> dict[str, Any]:
    base = {
        "id": item_id,
        "title": "Black earbuds",
        "category": "electronics",
        "color": "black",
        "campusArea": "Library",
        "date": "2026-11-20",
        "description": "Wireless earbuds in a case.",
    }
    return {**base, **fields}


def case_file(**overrides: Any) -> str:
    data = {
        "name": "tiny",
        "version": 2,
        "found": [
            post("F1"),
            post("F2", title="Red umbrella", category="other", color="red", date="2026-11-22"),
            post("F3", title="Blue bottle", category="other", color="blue", date="2026-11-21"),
        ],
        "lost": [
            {**post("L1"), "match": "F1"},
            {**post("L2", title="Red umbrella", category="other", color="red"), "match": "F2"},
            {**post("L3", title="Gold ring", category="accessories", color="gold"), "match": None},
        ],
    }
    return json.dumps({**data, **overrides})


def test_a_case_file_is_parsed() -> None:
    cases = parse_cases(case_file())
    assert (cases.name, cases.version) == ("tiny", 2)
    assert [item.id for item in cases.found] == ["F2", "F3", "F1"]  # newest first
    assert [(q.item.id, q.match) for q in cases.queries] == [
        ("L1", "F1"),
        ("L2", "F2"),
        ("L3", None),
    ]
    lost = cases.queries[0].item
    assert (lost.type, lost.status, lost.category) == (
        ItemType.LOST,
        ItemStatus.ACTIVE,
        ItemCategory.ELECTRONICS,
    )
    assert (lost.owner_uid, lost.owner_name, lost.questions) == ("evaluation-lost", "", ())
    assert cases.found[0].owner_uid == "evaluation-found"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "not JSON"),
        ("[]", "list of found posts"),
        (case_file(found={}), "list of found posts"),
        (case_file(lost=[]), "at least one lost post"),
        (case_file(lost="L1"), "at least one lost post"),
        (case_file(found=[post("F1"), post("F1")]), "IDs repeat"),
        (case_file(found=["F1"]), "must be a JSON object"),
        (case_file(lost=[7]), "must be a JSON object"),
        (case_file(found=[{**post("F1"), "title": 5}]), "lacks text fields ['title']"),
        (case_file(found=[post("F1", category="shoes")]), "unknown category"),
        (case_file(lost=[{**post("L1"), "match": "F9"}]), "names an unknown match"),
        (case_file(version="2"), "whole number"),
        (case_file(version=True), "whole number"),
    ],
)
def test_bad_case_files_are_refused(text: str, message: str) -> None:
    with pytest.raises(CaseError, match=message.replace("[", r"\[").replace("]", r"\]")):
        parse_cases(text)


def listing(answers: dict[str, tuple[str, ...]], failed: Sequence[str] = ()) -> Any:
    def method(source: Item, candidates: Sequence[Item]) -> Outcome:
        assert [item.id for item in candidates] == ["F2", "F3", "F1"]
        return Outcome(answers[source.id], 10.0, failed=source.id in failed)

    return method


def test_a_perfect_method_scores_one_and_never_false_alarms() -> None:
    cases = parse_cases(case_file())
    outcomes = run(cases, listing({"L1": ("F1",), "L2": ("F2",), "L3": ()}))
    metrics = score(cases, outcomes)
    assert (metrics["queries"], metrics["queriesWithMatch"], metrics["queriesWithoutMatch"]) == (
        3,
        2,
        1,
    )
    assert metrics["recallAt"] == {"1": 1.0, "3": 1.0, "5": 1.0}
    assert metrics["precisionAt"] == {"1": 1.0, "3": 0.3333, "5": 0.2}
    assert (metrics["mrr"], metrics["listedPrecision"], metrics["listedRecall"]) == (1.0, 1.0, 1.0)
    assert (metrics["falsePositiveRate"], metrics["falseAlarmRate"]) == (0.0, 0.0)
    assert (metrics["failures"], metrics["meanListed"]) == (0, 0.6667)


def test_wrong_and_late_listings_are_counted() -> None:
    cases = parse_cases(case_file())
    answers = {"L1": ("F3", "F2", "F1"), "L2": ("F1",), "L3": ("F1", "F2")}
    metrics = score(cases, run(cases, listing(answers, failed=["L2"])))
    assert metrics["recallAt"] == {"1": 0.0, "3": 0.5, "5": 0.5}
    assert metrics["mrr"] == round((1 / 3) / 2, 4)
    assert metrics["listedPrecision"] == round(1 / 6, 4)
    assert metrics["listedRecall"] == 0.5
    # 3 found posts per query; 2 queries have one match each: 9 - 2 = 7 wrong pairs.
    assert metrics["falsePositiveRate"] == round(5 / 7, 4)
    assert (metrics["falseAlarmRate"], metrics["failures"]) == (1.0, 1)
    assert metrics["latencyMs"] == {"mean": 10.0, "median": 10.0, "max": 10.0}


def test_no_query_to_measure_on_is_none_not_zero() -> None:
    cases = parse_cases(case_file(lost=[{**post("L1"), "match": None}]))
    metrics = score(cases, [Outcome((), 1.0)])
    assert metrics["recallAt"] == {"1": None, "3": None, "5": None}
    assert (metrics["mrr"], metrics["listedPrecision"], metrics["listedRecall"]) == (
        None,
        None,
        None,
    )
    assert metrics["falseAlarmRate"] == 0.0


def test_per_query_lists_what_each_query_got() -> None:
    cases = parse_cases(case_file())
    outcomes = [Outcome(("F1",), 1.25), Outcome((), 2.0, failed=True), Outcome(("F3",), 3.0)]
    assert per_query(cases, outcomes)[:2] == [
        {"query": "L1", "match": "F1", "listed": ["F1"], "failed": False, "latencyMs": 1.2},
        {"query": "L2", "match": "F2", "listed": [], "failed": True, "latencyMs": 2.0},
    ]


@pytest.mark.parametrize("name", ["dev.json", "heldout.json"])
def test_the_committed_case_files_are_valid(name: str) -> None:
    cases: CaseSet = parse_cases((REPO / "evaluation" / "matching" / name).read_text("utf-8"))
    assert len(cases.queries) >= 16
    assert any(q.match is None for q in cases.queries)
    assert any(q.match is not None for q in cases.queries)


# --- The command-line tool --------------------------------------------------------------------


@pytest.fixture
def cases_path(tmp_path: Path) -> Path:
    path = tmp_path / "cases.json"
    path.write_text(case_file(), encoding="utf-8")
    return path


def test_the_rule_method_needs_no_model(
    cases_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.json"
    assert evaluate_matching.main([str(cases_path), "--out", str(out)]) == 0
    report = json.loads(out.read_text("utf-8"))
    assert report["model"] is None
    assert report["cases"] == {
        "file": "cases.json",
        "name": "tiny",
        "version": 2,
        "sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
    }
    assert list(report["results"]) == ["rule"]
    rule = report["results"]["rule"]
    assert rule["metrics"]["recallAt"]["1"] == 1.0
    assert [q["query"] for q in rule["perQuery"]] == ["L1", "L2", "L3"]
    printed = capsys.readouterr().out
    assert printed.startswith("rule    R@1 1.0")
    assert f"report written to {out}" in printed


def rate(request: AIRequest) -> str:
    """Likely only when both notes name the same colour word, as a stand-in judge."""
    text = text_of(request)
    if "match_verify" in request.task:
        same = sum(text.count(f'"{c}"') == 2 for c in ("black", "red", "blue", "gold"))
        return json.dumps({"likelihood": 9 if same else 1})
    return json.dumps({"matches": []})


def test_every_method_runs_against_a_local_model(cases_path: Path, tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    local = FakeLocal(rate)
    argv = [str(cases_path), "--methods", "rule, ai,hybrid", "--out", str(out)]
    assert evaluate_matching.main(argv, local=local) == 0
    results = json.loads(out.read_text("utf-8"))["results"]
    assert list(results) == ["rule", "ai", "hybrid"]
    assert results["ai"]["metrics"]["listedRecall"] == 0.0  # the fake ranks nothing
    assert results["hybrid"]["metrics"]["recallAt"]["1"] == 1.0
    assert {r.task for r in local.requests} == {"match_rank", "match_verify"}


def test_an_unavailable_model_is_a_counted_failure(cases_path: Path, tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    argv = [str(cases_path), "--methods", "hybrid", "--out", str(out)]
    assert evaluate_matching.main(argv, local=FakeLocal(DOWN)) == 0
    metrics = json.loads(out.read_text("utf-8"))["results"]["hybrid"]["metrics"]
    assert metrics["failures"] == 3  # every query shares the description's words
    assert metrics["listedRecall"] == 0.0


def test_ai_methods_need_a_model_name(
    cases_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.json"
    assert evaluate_matching.main([str(cases_path), "--methods", "ai", "--out", str(out)]) == 1
    assert "need --ollama-model" in capsys.readouterr().err
    assert not out.exists()


def test_a_remote_or_cloud_ollama_is_refused(
    cases_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.json"
    base = [str(cases_path), "--methods", "hybrid", "--out", str(out)]
    remote = [*base, "--ollama-model", "m", "--ollama-url", "http://203.0.113.9:11434"]
    assert evaluate_matching.main(remote) == 1
    assert evaluate_matching.main([*base, "--ollama-model", "gpt-oss:120b-cloud"]) == 1
    assert capsys.readouterr().err.count("evaluation stopped") == 2
    assert not out.exists()


def test_the_tool_closes_the_ollama_it_built(
    cases_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[bool] = []
    built = OllamaProvider
    monkeypatch.setattr(built, "close", lambda _self: closed.append(True))
    monkeypatch.setattr(built, "generate", lambda _self, _request: (_ for _ in ()).throw(DOWN))
    out = tmp_path / "report.json"
    argv = [str(cases_path), "--methods", "hybrid", "--ollama-model", "m", "--out", str(out)]
    assert evaluate_matching.main(argv) == 0
    assert closed == [True]
    assert json.loads(out.read_text("utf-8"))["model"] == "m"


@pytest.mark.parametrize("bad", ["", "rule,magic"])
def test_unknown_methods_are_refused(cases_path: Path, tmp_path: Path, bad: str) -> None:
    with pytest.raises(SystemExit):
        evaluate_matching.main([str(cases_path), "--methods", bad, "--out", str(tmp_path / "r")])


def test_an_unreadable_case_file_stops_the_tool(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "missing.json"
    assert evaluate_matching.main([str(missing), "--out", str(tmp_path / "r.json")]) == 1
    assert "evaluation stopped" in capsys.readouterr().err


def test_python_dash_m_runs_the_tool(
    cases_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["evaluate_matching", str(cases_path), "--out", str(out)])
    monkeypatch.delitem(sys.modules, "findback_backend.tools.evaluate_matching")
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("findback_backend.tools.evaluate_matching", run_name="__main__")
    assert stopped.value.code == 0
    assert list(json.loads(out.read_text("utf-8"))["results"]) == ["rule"]
