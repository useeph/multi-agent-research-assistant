"""CLI:  python -m research_assistant "question" -o reports/x.md"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    p = argparse.ArgumentParser(prog="research_assistant",
                                description="Multi-agent research assistant (Claude + LangGraph + MCP)")
    p.add_argument("question")
    p.add_argument("-o", "--output", help="write the markdown report to this file")
    p.add_argument("--model", default=None, help="e.g. claude-sonnet-5-5 (default) or claude-opus-5-5")
    p.add_argument("--writer-prompt", default="baseline", choices=["baseline", "strict"])
    p.add_argument("--max-subquestions", type=int, default=4)
    p.add_argument("--max-tool-calls", type=int, default=4, help="per sub-question")
    p.add_argument("--trace", help="write full graph state (plan, notes, sources, tool calls) as JSON")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")

    from .graph import run_research

    state = asyncio.run(run_research(
        args.question, model=args.model, writer_prompt=args.writer_prompt,
        max_subquestions=args.max_subquestions, max_tool_calls=args.max_tool_calls))
    report = state["report"]
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"Report written to {out}", file=sys.stderr)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(report)
    if args.trace:
        Path(args.trace).parent.mkdir(parents=True, exist_ok=True)
        Path(args.trace).write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
