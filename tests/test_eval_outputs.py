"""Checks the eval table writer and judge parsing with Claude mocked (no API calls)."""
import csv
import json
from types import SimpleNamespace as NS

from evals import run_eval


def test_judge_clamps_and_parses():
    class FakeJudge:
        def create(self, **kw):
            assert kw["json_schema"]["required"][:4] == run_eval.CRITERIA
            body = {"relevance": 7, "groundedness": 4, "citation_quality": 0,
                    "completeness": 3, "rationale": "ok"}
            return NS(content=[NS(type="text", text=json.dumps(body))], stop_reason="end_turn")

    s = run_eval.judge(FakeJudge(), "q?", {"report": "r", "sources": [], "findings": []})
    assert (s["relevance"], s["citation_quality"]) == (5, 1)


def test_write_outputs(tmp_path):
    rows = [
        {"question_id": "q01", "config": "A", "relevance": 4, "groundedness": 4,
         "citation_quality": 3, "completeness": 4, "overall": 3.75, "n_sources": 2,
         "n_tool_calls": 3, "seconds": 1.0, "rationale": "x", "report": "r"},
        {"question_id": "q01", "config": "B", "relevance": 5, "groundedness": 5,
         "citation_quality": 5, "completeness": 4, "overall": 4.75, "n_sources": 2,
         "n_tool_calls": 3, "seconds": 1.0, "rationale": "y", "report": "r"},
    ]
    summary = run_eval.write_outputs(rows, [{"name": "A"}, {"name": "B"}], tmp_path,
                                     {"n_questions": 1, "judge_model": "fake"})
    text = summary.read_text()
    assert "| A | 4.00 | 4.00 | 3.00 | 4.00 | 3.75 | 1 |" in text
    assert "| q01 | 3.75 | 4.75 |" in text
    csv_file = next(tmp_path.glob("*_scores.csv"))
    assert len(list(csv.DictReader(open(csv_file)))) == 2
