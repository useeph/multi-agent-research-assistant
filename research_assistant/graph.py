"""LangGraph StateGraph: planner -> researcher -> writer."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import AbstractAsyncContextManager
from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from .citations import SourceRegistry, finalize_report
from .llm import LLM, check_refusal, text_of
from .prompts import PLANNER_SYSTEM, RESEARCHER_SYSTEM, WRITER_PROMPTS
from .tools_client import ToolProvider, mcp_tools

log = logging.getLogger(__name__)

ToolFactory = Callable[[], AbstractAsyncContextManager[ToolProvider]]

PLAN_SCHEMA = {
    "type": "object",
    "properties": {"sub_questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["sub_questions"],
    "additionalProperties": False,
}


class ResearchState(TypedDict, total=False):
    question: str
    sub_questions: list[str]
    findings: list[dict[str, str]]  # {"sub_question", "notes"}
    sources: list[dict[str, str]]  # serialized Source objects
    draft: str
    report: str
    tool_calls: list[dict[str, Any]]  # trace of tool calls for debugging/evals


def parse_plan(text: str, limit: int) -> list[str]:
    try:
        data = json.loads(text)
        subs = data["sub_questions"] if isinstance(data, dict) else data
    except (json.JSONDecodeError, KeyError, TypeError):
        # Fallback: one sub-question per non-empty line.
        subs = [ln.strip(" -*0123456789.").strip() for ln in text.splitlines()]
    subs = [s for s in (str(x).strip() for x in subs) if s]
    return subs[:limit]


def register_tool_result(name: str, args: dict[str, Any], raw: str, reg: SourceRegistry) -> str:
    """Register sources found in a tool result; return labelled text for the model."""
    if raw.startswith("ERROR"):
        return raw
    if name == "web_search":
        try:
            results = json.loads(raw)
        except json.JSONDecodeError:
            return raw
        if isinstance(results, dict):  # {"error": ...}
            return json.dumps(results)
        lines = []
        for r in results:
            if not r.get("url"):
                continue
            src = reg.add(r.get("title", ""), r["url"], r.get("snippet", ""))
            lines.append(f"[{src.id}] {src.title} - {src.location}\n{r.get('snippet', '')}")
        return "\n\n".join(lines) or "No results."
    if name == "read_local_file":
        path = str(args.get("path", "")).replace("\\", "/")
        src = reg.add(path, f"corpus/{path}", raw[:300])
        return f"[{src.id}] corpus/{path}\n\n{raw}"
    return raw


def build_graph(
    llm: LLM,
    tool_factory: ToolFactory = mcp_tools,
    writer_prompt: str = "baseline",
    max_subquestions: int = 4,
    max_tool_calls: int = 4,
):
    writer_system = WRITER_PROMPTS.get(writer_prompt, writer_prompt)

    async def planner(state: ResearchState) -> dict:
        msg = await asyncio.to_thread(
            llm.create,
            system=PLANNER_SYSTEM.format(n=max_subquestions),
            messages=[{"role": "user", "content": state["question"]}],
            max_tokens=4000,
            json_schema=PLAN_SCHEMA,
        )
        check_refusal(msg)
        subs = parse_plan(text_of(msg), max_subquestions) or [state["question"]]
        log.info("planner: %d sub-questions", len(subs))
        return {"sub_questions": subs}

    async def research_one(sub_q: str, question: str, tools: ToolProvider,
                           reg: SourceRegistry, trace: list) -> str:
        tool_defs = tools.anthropic_tools()
        messages: list[dict[str, Any]] = [
            {"role": "user",
             "content": f"Overall question: {question}\n\nYour sub-question: {sub_q}"}
        ]
        calls = 0
        system = RESEARCHER_SYSTEM.format(max_calls=max_tool_calls)
        while True:
            budget_left = calls < max_tool_calls
            msg = await asyncio.to_thread(
                llm.create, system=system, messages=messages, tools=tool_defs,
                tool_choice={"type": "auto"} if budget_left else {"type": "none"},
            )
            check_refusal(msg)
            tool_uses = [b for b in msg.content if getattr(b, "type", None) == "tool_use"]
            if msg.stop_reason != "tool_use" or not tool_uses:
                return text_of(msg)
            messages.append({"role": "assistant", "content": msg.content})
            results = []
            for tu in tool_uses:
                calls += 1
                args = dict(tu.input or {})
                try:
                    raw = await tools.call_tool(tu.name, args)
                    content, is_error = register_tool_result(tu.name, args, raw, reg), False
                except Exception as exc:  # report tool failures back to the model
                    content, is_error = f"Tool error: {exc}", True
                trace.append({"sub_question": sub_q, "tool": tu.name, "args": args})
                results.append({"type": "tool_result", "tool_use_id": tu.id,
                                "content": content, "is_error": is_error})
            if calls >= max_tool_calls:
                results.append({"type": "text",
                                "text": "Tool budget used up. Write your research notes now."})
            messages.append({"role": "user", "content": results})

    async def researcher(state: ResearchState) -> dict:
        reg = SourceRegistry()
        trace: list[dict[str, Any]] = []
        findings = []
        async with tool_factory() as tools:
            for sub_q in state["sub_questions"]:
                notes = await research_one(sub_q, state["question"], tools, reg, trace)
                findings.append({"sub_question": sub_q, "notes": notes})
        log.info("researcher: %d sources, %d tool calls", len(reg.all()), len(trace))
        return {"findings": findings, "sources": [s.to_dict() for s in reg.all()],
                "tool_calls": trace}

    async def writer(state: ResearchState) -> dict:
        reg = SourceRegistry.from_dicts(state.get("sources", []))
        notes = "\n\n".join(
            f"### {f['sub_question']}\n{f['notes']}" for f in state.get("findings", [])
        )
        source_list = "\n".join(f"[{s.id}] {s.title} - {s.location}" for s in reg.all())
        prompt = (f"Question: {state['question']}\n\n# Research notes\n\n{notes}\n\n"
                  f"# Available sources\n{source_list or '(none)'}")
        msg = await asyncio.to_thread(
            llm.create, system=writer_system,
            messages=[{"role": "user", "content": prompt}], max_tokens=16000,
        )
        check_refusal(msg)
        draft = text_of(msg)
        report, _ = finalize_report(draft, reg.all())
        return {"draft": draft, "report": report}

    g = StateGraph(ResearchState)
    g.add_node("planner", planner)
    g.add_node("researcher", researcher)
    g.add_node("writer", writer)
    g.add_edge(START, "planner")
    g.add_edge("planner", "researcher")
    g.add_edge("researcher", "writer")
    g.add_edge("writer", END)
    return g.compile()


async def run_research(question: str, *, model: str | None = None,
                       writer_prompt: str = "baseline", max_subquestions: int = 4,
                       max_tool_calls: int = 4, llm: LLM | None = None,
                       tool_factory: ToolFactory = mcp_tools) -> ResearchState:
    graph = build_graph(llm or LLM(model=model), tool_factory, writer_prompt,
                        max_subquestions, max_tool_calls)
    return await graph.ainvoke({"question": question})
