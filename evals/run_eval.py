"""Compare two research-assistant configurations with an LLM-as-judge.

Usage:
    python -m evals.run_eval                       # all 15 questions, both configs
    python -m evals.run_eval --limit 3             # quick smoke run
    python -m evals.run_eval --configs evals/configs.json --judge-model claude-opus-5-5

Outputs (in evals/results/):
    <stamp>_scores.csv     one row per (question, config) with the four 1-5 scores
    <stamp>_summary.md     mean scores per config + per-question table
    <stamp>_reports.jsonl  the generated reports and judge rationales
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_assistant.graph import run_research  # noqa: E402
from research_assistant.llm import LLM, check_refusal, text_of  # noqa: E402

CRITERIA = ["relevance", "groundedness", "citation_quality", "completeness"]
RUBRIC = (Path(__file__).parent / "rubric.md").read_text(encoding="utf-8")

JUDGE_SYSTEM = (
    "You are a strict, impartial evaluator of research reports. Score the report "
    "against the rubric below. Judge groundedness ONLY against the provided "
    "source snippets and research notes, not your own knowledge.\n\n" + RUBRIC
)

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        **{c: {"type": "integer"} for c in CRITERIA},
        "rationale": {"type": "string"},
    },
    "required": CRITERIA + ["rationale"],
    "additionalProperties": False,
}


def judge(judge_llm: LLM, question: str, state: dict) -> dict:
    sources = "\n".join(
        f"[{s['id']}] {s['title']} - {s['location']}\n    snippet: {s.get('snippet', '')[:300]}"
        for s in state.get("sources", [])
    ) or "(no sources)"
    notes = "\n\n".join(f"### {f['sub_question']}\n{f['notes']}" for f in state.get("findings", []))
    prompt = (f"# Question\n{question}\n\n# Report under evaluation\n{state['report']}\n\n"
              f"# Research notes the writer had\n{notes}\n\n# Sources retrieved\n{sources}")
    msg = judge_llm.create(system=JUDGE_SYSTEM, messages=[{"role": "user", "content": prompt}],
                           max_tokens=4000, json_schema=JUDGE_SCHEMA)
    check_refusal(msg)
    data = json.loads(text_of(msg))
    for c in CRITERIA:
        data[c] = max(1, min(5, int(data[c])))
    return data


async def run_one(cfg: dict, q: dict, judge_llm: LLM) -> dict:
    t0 = time.time()
    state = await run_research(q["question"], model=cfg.get("model"),
                               writer_prompt=cfg.get("writer_prompt", "baseline"),
                               max_subquestions=cfg.get("max_subquestions", 3),
                               max_tool_calls=cfg.get("max_tool_calls", 3))
    elapsed = time.time() - t0
    scores = await asyncio.to_thread(judge, judge_llm, q["question"], state)
    return {"question_id": q["id"], "config": cfg["name"], **{c: scores[c] for c in CRITERIA},
            "overall": round(statistics.mean(scores[c] for c in CRITERIA), 2),
            "n_sources": len(state.get("sources", [])),
            "n_tool_calls": len(state.get("tool_calls", [])),
            "seconds": round(elapsed, 1), "rationale": scores["rationale"],
            "report": state["report"]}


def write_outputs(rows: list[dict], configs: list[dict], out_dir: Path, meta: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    cols = ["question_id", "config", *CRITERIA, "overall", "n_sources", "n_tool_calls", "seconds"]
    with open(out_dir / f"{stamp}_scores.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    with open(out_dir / f"{stamp}_reports.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    lines = [f"# Eval results ({stamp})", "",
             f"- Questions: {meta['n_questions']}  |  Judge: `{meta['judge_model']}`", ""]
    for cfg in configs:
        lines.append(f"- **{cfg['name']}**: `{json.dumps({k: v for k, v in cfg.items() if k != 'name'})}`")
    lines += ["", "## Mean scores (1-5)", "",
              "| Config | " + " | ".join(CRITERIA) + " | overall | n |",
              "|---" * (len(CRITERIA) + 3) + "|"]
    for cfg in configs:
        rs = [r for r in rows if r["config"] == cfg["name"]]
        if not rs:
            continue
        means = [f"{statistics.mean(r[c] for r in rs):.2f}" for c in CRITERIA + ["overall"]]
        lines.append(f"| {cfg['name']} | " + " | ".join(means) + f" | {len(rs)} |")
    lines += ["", "## Per question (overall)", "",
              "| Question | " + " | ".join(c["name"] for c in configs) + " |",
              "|---" * (len(configs) + 1) + "|"]
    for qid in sorted({r["question_id"] for r in rows}):
        cells = []
        for cfg in configs:
            m = [r for r in rows if r["question_id"] == qid and r["config"] == cfg["name"]]
            cells.append(str(m[0]["overall"]) if m else "-")
        lines.append(f"| {qid} | " + " | ".join(cells) + " |")
    summary = out_dir / f"{stamp}_summary.md"
    summary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


async def main_async(args) -> None:
    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))[: args.limit]
    configs = json.loads(Path(args.configs).read_text(encoding="utf-8"))
    judge_llm = LLM(model=args.judge_model, effort="medium")
    rows = []
    for q in questions:
        for cfg in configs:
            print(f"[{q['id']}] {cfg['name']} ...", flush=True)
            try:
                rows.append(await run_one(cfg, q, judge_llm))
                print(f"    overall={rows[-1]['overall']}", flush=True)
            except Exception as exc:  # keep going; failed rows are reported, not scored
                print(f"    FAILED: {exc}", flush=True)
    summary = write_outputs(rows, configs, Path(args.out_dir),
                            {"n_questions": len(questions), "judge_model": args.judge_model})
    print(summary.read_text(encoding="utf-8"))


def main() -> None:
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--questions", default=str(Path(__file__).parent / "questions.json"))
    p.add_argument("--configs", default=str(Path(__file__).parent / "configs.json"))
    p.add_argument("--judge-model", default="claude-opus-5-5")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--out-dir", default=str(Path(__file__).parent / "results"))
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
