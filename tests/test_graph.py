"""Graph wiring tests with Claude mocked out."""

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS

import pytest

from research_assistant.graph import build_graph, parse_plan, register_tool_result
from research_assistant.citations import SourceRegistry
from research_assistant.prompts import PLANNER_SYSTEM


def text_msg(text, stop="end_turn"):
    return NS(content=[NS(type="text", text=text)], stop_reason=stop)


def tool_msg(name, args, tid="tu_1"):
    return NS(content=[NS(type="thinking", thinking=""),
                       NS(type="tool_use", id=tid, name=name, input=args)],
              stop_reason="tool_use")


class FakeLLM:
    """Routes on the system prompt to impersonate planner / researcher / writer."""

    def __init__(self, tool_name="web_search", tool_args=None):
        self.calls = []
        self.tool_name = tool_name
        self.tool_args = tool_args or {"query": "q"}

    def create(self, *, system, messages, tools=None, tool_choice=None, **kw):
        self.calls.append(dict(system=system, messages=messages, tools=tools,
                               tool_choice=tool_choice, **kw))
        if system.startswith("You are the planning agent"):
            return text_msg(json.dumps({"sub_questions": ["sub A", "sub B"]}))
        if system.startswith("You are the research agent"):
            last = messages[-1]["content"]
            if isinstance(last, str):  # first turn -> call a tool
                return tool_msg(self.tool_name, self.tool_args)
            result = next(b for b in last if b["type"] == "tool_result")
            sid = result["content"].split("]")[0].lstrip("[")
            return text_msg(f"- fact from tool [{sid}]")
        if system.startswith("You are the writing agent"):
            return text_msg("## Summary\nAnswer [S1]. Bogus [S99].")
        raise AssertionError("unexpected system prompt")


class FakeTools:
    def __init__(self, responses):
        self.responses = responses
        self.called = []

    def anthropic_tools(self):
        return [{"name": "web_search", "description": "", "input_schema": {"type": "object"}}]

    async def call_tool(self, name, arguments):
        self.called.append((name, arguments))
        return self.responses[name]


def factory_for(tools):
    @asynccontextmanager
    async def factory():
        yield tools
    return factory


SEARCH_JSON = json.dumps([{"title": "Example", "url": "https://example.com/x", "snippet": "s"}])


@pytest.mark.asyncio
async def test_graph_runs_planner_researcher_writer_in_order():
    llm = FakeLLM()
    tools = FakeTools({"web_search": SEARCH_JSON})
    graph = build_graph(llm, factory_for(tools), max_subquestions=3)
    state = await graph.ainvoke({"question": "What is X?"})

    roles = [c["system"].split()[3] for c in llm.calls]
    assert roles[0] == "planning" and roles[-1] == "writing"
    assert roles.count("research") == 4  # 2 sub-questions x (tool call + notes)
    assert state["sub_questions"] == ["sub A", "sub B"]
    assert len(state["findings"]) == 2
    assert tools.called == [("web_search", {"query": "q"})] * 2
    # same URL returned twice -> deduplicated into one source
    assert [s["id"] for s in state["sources"]] == ["S1"]
    assert "Answer [1]." in state["report"]
    assert "[1] [Example](https://example.com/x)" in state["report"]
    assert "S99" not in state["report"]
    # tool results were passed back as a single user message after the assistant turn
    research_call = llm.calls[2]
    assert research_call["messages"][1]["role"] == "assistant"
    assert research_call["messages"][2]["content"][0]["type"] == "tool_result"
    # planner requested structured JSON output
    assert llm.calls[0]["json_schema"]["required"] == ["sub_questions"]
    assert PLANNER_SYSTEM.format(n=3) == llm.calls[0]["system"]


@pytest.mark.asyncio
async def test_tool_budget_switches_tool_choice_to_none():
    llm = FakeLLM()

    class LoopingLLM(FakeLLM):
        def create(self, *, system, messages, tools=None, tool_choice=None, **kw):
            if system.startswith("You are the research agent") and tool_choice == {"type": "auto"}:
                self.calls.append(dict(system=system, tool_choice=tool_choice))
                return tool_msg("web_search", {"query": "again"}, tid=f"t{len(self.calls)}")
            return super().create(system=system, messages=messages, tools=tools,
                                  tool_choice=tool_choice, **kw)

    llm = LoopingLLM()
    tools = FakeTools({"web_search": SEARCH_JSON})
    graph = build_graph(llm, factory_for(tools), max_subquestions=1, max_tool_calls=2)
    state = await graph.ainvoke({"question": "Q"})
    assert len(tools.called) == 2  # budget respected
    assert any(c.get("tool_choice") == {"type": "none"} for c in llm.calls)
    assert state["report"]


@pytest.mark.asyncio
async def test_tool_exception_is_reported_as_error_result():
    class Boom(FakeTools):
        async def call_tool(self, name, arguments):
            raise RuntimeError("network down")

    class CheckLLM(FakeLLM):
        def create(self, *, system, messages, **kw):
            if system.startswith("You are the research agent") and not isinstance(messages[-1]["content"], str):
                res = messages[-1]["content"][0]
                assert res["is_error"] is True and "network down" in res["content"]
                return text_msg("- no evidence found")
            return super().create(system=system, messages=messages, **kw)

    graph = build_graph(CheckLLM(), factory_for(Boom({})), max_subquestions=1)
    state = await graph.ainvoke({"question": "Q"})
    assert state["sources"] == []


def test_parse_plan_json_and_fallback():
    assert parse_plan('{"sub_questions": ["a", "b", "c"]}', 2) == ["a", "b"]
    assert parse_plan("1. first\n2. second\n", 5) == ["first", "second"]


def test_register_tool_result_labels_sources():
    reg = SourceRegistry()
    out = register_tool_result("web_search", {}, SEARCH_JSON, reg)
    assert out.startswith("[S1] Example - https://example.com/x")
    out2 = register_tool_result("read_local_file", {"path": "notes.md"}, "body", reg)
    assert out2.startswith("[S2] corpus/notes.md")
    assert register_tool_result("read_local_file", {"path": "x"}, "ERROR: nope", reg) == "ERROR: nope"
    assert len(reg.all()) == 2


@pytest.mark.asyncio
async def test_real_mcp_server_over_stdio_with_mocked_claude(tmp_path, monkeypatch):
    """Spawns the actual MCP server subprocess; Claude is mocked. No network used."""
    from research_assistant.tools_client import mcp_tools

    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "notes.md").write_text("The answer is 42.", encoding="utf-8")
    monkeypatch.setenv("RA_CORPUS_DIR", str(corpus))

    async with mcp_tools() as tools:
        names = {t["name"] for t in tools.anthropic_tools()}
        assert names == {"web_search", "read_local_file", "list_corpus_files"}
        assert json.loads(await tools.call_tool("list_corpus_files", {})) == ["notes.md"]
        assert (await tools.call_tool("read_local_file", {"path": "../x.md"})).startswith("ERROR")

    llm = FakeLLM(tool_name="read_local_file", tool_args={"path": "notes.md"})
    graph = build_graph(llm, mcp_tools, max_subquestions=1)
    state = await graph.ainvoke({"question": "What is the answer?"})
    assert state["sources"][0]["location"] == "corpus/notes.md"
    assert "local file: `corpus/notes.md`" in state["report"]
