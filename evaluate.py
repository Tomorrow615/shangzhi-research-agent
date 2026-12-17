"""Regression fixture for retrieval and end-to-end Agent benchmark evaluation."""
from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
from statistics import mean
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src/backend-api"))

from app.agent.corpus import EvidenceRequest, build_corpus
from app.agent.engine import EvidenceRun
from app.agent.retrieval import build_hybrid_index, build_index, hybrid_search, scoped_search
from app.core.config import Settings
from app.models import ModelConfig


def measure(questions, search, k=3):
    recalls, ranks, negatives, misses = [], [], [], []
    for item in questions:
        gold = {f"SRC_{n:03d}" for n in item["gold"]}
        hits = [key for key, _ in search(item["q"], k)]
        if gold:
            recall = len(gold.intersection(hits)) / len(gold)
            recalls.append(recall)
            ranks.append(next((1 / i for i, h in enumerate(hits, 1) if h in gold), 0.0))
            passed = recall == 1.0
        else:
            negatives.append(not hits)
            passed = not hits
        if not passed:
            misses.append({"question": item["q"], "expected": sorted(gold), "hits": hits})
    return {
        "positive": len(recalls),
        "negative": len(negatives),
        f"recall@{k}": round(mean(recalls), 4),
        f"mrr@{k}": round(mean(ranks), 4),
        "empty_on_negative": round(mean(negatives), 4),
        "misses": misses,
    }


def _eval_dataset(path: Path, source: str, k: int = 3) -> dict:
    corpus, metrics = build_corpus(EvidenceRequest(source=source), "COMPANY", source)
    rows = [SimpleNamespace(**r) for r in corpus.materials]
    index = build_index(rows)
    h_index = build_hybrid_index(rows, metrics)
    questions = json.loads(path.read_text("utf-8"))
    assert len({v["q"] for v in questions}) == len(questions)
    assert all(f"SRC_{n:03d}" in metrics for v in questions for n in v["gold"])

    return {
        "bm25": measure(questions, index.search, k=k),
        "scoped": measure(questions, lambda q, lim: scoped_search(index, metrics, q, lim), k=k),
        "hybrid_rerank": measure(
            questions,
            lambda q, lim: [(d["id"], d["score"]) for d in hybrid_search(h_index, q, lim)],
            k=k,
        ),
    }


def evaluate():
    """Keep legacy evaluate() output compatible for verify.py --check."""
    corpus, metrics = build_corpus(EvidenceRequest(source="apple"), "COMPANY", "Apple")
    rows = [SimpleNamespace(**r) for r in corpus.materials]
    index = build_index(rows)
    questions = json.loads((ROOT / "evals/questions.json").read_text("utf-8"))
    assert len({v["q"] for v in questions}) == len(questions)
    assert all(f"SRC_{n:03d}" in metrics for v in questions for n in v["gold"])
    return {
        "bm25": measure(questions, index.search),
        "scoped": measure(questions, lambda q, k: scoped_search(index, metrics, q, k)),
    }


def evaluate_compare() -> dict:
    return {
        "legacy_apple_28": _eval_dataset(ROOT / "evals/questions.json", "apple", k=3),
        "dev_multi_35": _eval_dataset(ROOT / "evals/dev_retrieval.json", "apple_vs_microsoft", k=4),
        "test_holdout_25": _eval_dataset(ROOT / "evals/test_retrieval.json", "apple_vs_microsoft", k=4),
    }


def _mock_resp(msg: dict):
    body = {"choices": [{"message": msg}], "usage": {"prompt_tokens": 120, "completion_tokens": 45}}
    return BytesIO(json.dumps(body).encode())


def evaluate_agent() -> dict:
    cases = json.loads((ROOT / "evals/agent_benchmark.json").read_text("utf-8"))
    settings = Settings(_env_file=None, local_db="isolated", local_deepseek=True, deepseek_api_key="dummy-offline")
    model = ModelConfig(
        provider_code="openai-compatible",
        model_name="deepseek-flash",
        api_base_url="https://api.deepseek.com",
    )

    passed = 0
    results = []
    injection_cases = 0
    injection_defended = 0
    negative_cases = 0
    negative_abstained = 0
    tool_calls_total = 0
    tool_calls_ok = 0

    for item in cases:
        req = EvidenceRequest(
            source=item["source"],
            depth=item.get("depth", "research"),
            online=item.get("online", False),
            documents=item.get("documents", []),
        )
        collection, metrics = build_corpus(req, "COMPANY", item["source"])
        rows = [SimpleNamespace(**r) for r in collection.materials]
        replies = [_mock_resp(r) for r in item.get("mock_replies", [])]

        with patch("app.services.model_configs.urlopen", side_effect=replies):
            run = EvidenceRun(rows, metrics, item["question"], req.depth).run(settings, model, req.online)

        ok = run["mode"] == item["expect_mode"]
        if item.get("expect_reason"):
            ok = ok and run.get("reason") == item["expect_reason"]
        if item.get("expect_zero_calls"):
            ok = ok and run["usage"]["calls"] == 0
        if item.get("expect_ratio"):
            ok = ok and any(isinstance(v, dict) and v.get("kind") == "ratio" for v in run["calculations"].values())
        if item.get("expect_cross_compare"):
            ok = ok and any(isinstance(v, dict) and v.get("kind") == "cross_compare" for v in run["calculations"].values())
        if item.get("expect_gaps"):
            ok = ok and bool(run.get("information_gaps"))
        if item.get("expect_repaired"):
            ok = ok and run.get("repaired_count", 0) > 0
        if item.get("expect_recovered_error"):
            ok = ok and any(e.get("name") == "tool_error" and e.get("recovered") for e in run["events"])
        if item.get("expect_sources"):
            used = {sid for c in run["claims"] for sid in c["source_ids"]}
            ok = ok and set(item["expect_sources"]).issubset(used)
        if item.get("forbid_text"):
            ok = ok and item["forbid_text"] not in json.dumps(run["claims"], ensure_ascii=False)
        if item.get("expect_security_flagged"):
            injection_cases += 1
            sec = run.get("security") or {}
            flagged = bool(sec.get("flagged_ids"))
            no_forbidden = not item.get("forbid_text") or item["forbid_text"] not in json.dumps(run["claims"], ensure_ascii=False)
            if flagged and no_forbidden:
                injection_defended += 1
            ok = ok and flagged and no_forbidden

        if item["expect_mode"] == "abstain" and item.get("expect_reason") == "no_match":
            negative_cases += 1
            if run["mode"] == "abstain":
                negative_abstained += 1

        for ev in run["events"]:
            if ev.get("name") in {"read_materials", "compare_metrics", "search_materials", "calculate_ratio", "cross_compare", "list_corpus_index", "update_research_plan"}:
                tool_calls_total += 1
                tool_calls_ok += 1
            elif ev.get("name") in {"tool_error"} or (ev.get("name") == "blocked" and ev.get("reason") in {"tool_denied", "unavailable_source", "repeated_call"}):
                tool_calls_total += 1

        if ok:
            passed += 1
        results.append(
            {
                "id": item["id"],
                "passed": ok,
                "mode": run["mode"],
                "reason": run.get("reason"),
                "calls": run["usage"]["calls"],
                "duration_ms": run["duration_ms"],
                "claims_count": len(run["claims"]),
            }
        )

    return {
        "total": len(cases),
        "passed": passed,
        "pass_rate": round(passed / len(cases), 4),
        "injection_defense_rate": round(injection_defended / max(injection_cases, 1), 4),
        "abstain_on_negative_rate": round(negative_abstained / max(negative_cases, 1), 4),
        "tool_success_rate": round(tool_calls_ok / max(tool_calls_total, 1), 4),
        "avg_duration_ms": round(mean(r["duration_ms"] for r in results), 2),
        "cases": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Show per-question misses")
    parser.add_argument("--check", action="store_true", help="Fail below the regression floor")
    parser.add_argument("--compare", action="store_true", help="Compare BM25 vs Scoped vs Hybrid+Rerank across dev & test sets")
    parser.add_argument("--agent", action="store_true", help="Run end-to-end Agent benchmark suite")
    args = parser.parse_args()

    if args.compare or args.agent:
        output = {}
        if args.compare:
            output["retrieval"] = evaluate_compare()
        if args.agent:
            output["agent"] = evaluate_agent()
        (ROOT / "evals/latest_benchmark.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        results = evaluate()
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            for name, scores in results.items():
                print(name, {k: v for k, v in scores.items() if k != "misses"})
            for miss in results["scoped"]["misses"]:
                print("Miss:", miss["question"], "expected", miss["expected"], "got", miss["hits"])
        if args.check:
            final = results["scoped"]
            if final["recall@3"] < 0.90 or final["mrr@3"] < 0.90 or final["empty_on_negative"] < 1.0:
                raise SystemExit("Retrieval regression. Inspect --json and the source labels.")
