# Multi-Agent Research Assistant

Ask a research question and get back a markdown report with numbered citations
linked to the web pages and local files it used.

Three Claude-powered agents run as a **LangGraph** `StateGraph`:

1. **Planner**: splits the question into focused sub-questions (structured JSON output).
2. **Researcher**: answers each sub-question with a tool-use loop. The tools come from an
   **MCP** server over stdio: `web_search` (DuckDuckGo via `ddgs`, or Tavily if
   `TAVILY_API_KEY` is set), `read_local_file` (limited to `corpus/`, path traversal
   blocked), and `list_corpus_files`.
3. **Writer**: turns the research notes into a report. Each tool result gets a source id
   (`[S3]`), and the writer cites those ids. Then `citations.py` renumbers them to
   `[1]`, `[2]`, ... in order of first appearance, drops any id that doesn't exist, and
   generates the References section itself, so the model can't invent a reference.

You can use it from a CLI, from a FastAPI endpoint (`POST /research`), or from an
**n8n** workflow that answers Gmail or Slack messages. An eval harness compares two
configurations using Claude as an LLM judge.

**Stack:** Python 3.12, Anthropic Python SDK (`anthropic` 2.x), LangGraph 1.x, MCP Python SDK
1.x (FastMCP), FastAPI, n8n, pytest.

## Architecture

```mermaid
flowchart LR
    subgraph Entry points
        CLI["CLI<br/>python -m research_assistant"]
        API["FastAPI<br/>POST /research"]
        N8N["n8n workflow<br/>Gmail / Slack trigger"]
    end
    N8N -->|HTTP| API
    CLI --> G
    API --> G

    subgraph G["LangGraph StateGraph"]
        P["Planner<br/>(Claude)"] --> R["Researcher<br/>(Claude + tool loop)"] --> W["Writer<br/>(Claude)"]
    end

    R <-->|"MCP over stdio"| S["MCP server (FastMCP)<br/>web_search / read_local_file / list_corpus_files"]
    S --> DDG["DuckDuckGo (ddgs)<br/>or Tavily"]
    S --> C["corpus/ (sandboxed)"]
    W --> F["citations.py<br/>[S#] → [n] + References"]
    F --> OUT["Markdown report"]
```

State carried through the graph (`ResearchState`): `question` → `sub_questions` →
`findings` (notes per sub-question) + `sources` + `tool_calls` → `draft` → `report`.

Model calls (`research_assistant/llm.py`):
- Default model `claude-sonnet-5-5`. Use `--model claude-opus-5-5` (or set `RA_MODEL`) to switch.
- Adaptive thinking (the default for these models) with `output_config.effort` set to `medium`.
- The planner and the judge use structured outputs (`output_config.format` JSON schema).
- The researcher's assistant turns are appended unchanged (append-only history). Once the
  tool budget is used up, the researcher is forced to stop calling tools with
  `tool_choice: none`. (Forced `any`/`tool` choices aren't supported on these models.)
- Server-side refusal fallbacks (`fallbacks: "default"`, beta
  `server-side-fallback-2026-07-01`) are on by default. Set `RA_FALLBACKS=0` to turn them off.

## Project layout

```
research_assistant/
  graph.py         LangGraph planner -> researcher -> writer
  llm.py           Anthropic SDK wrapper (model, effort, fallbacks, structured output)
  prompts.py       system prompts (two writer variants: baseline / strict)
  mcp_server.py    FastMCP server: web_search, read_local_file, list_corpus_files
  tools_client.py  MCP stdio client -> Anthropic tool schemas
  file_tools.py    corpus sandbox (path resolution + checks)
  citations.py     source registry, citation renumbering, references
  api.py           FastAPI app (POST /research, GET /health)
  __main__.py      CLI
evals/             15 questions, rubric, two configs, LLM-as-judge runner
n8n/               importable workflow + setup guide
corpus/            local documents the agent may read
tests/             pytest suite (Claude mocked)
```

## How to run

```bash
py -3.12 -m venv .venv            # Python 3.11+ works
.venv\Scripts\activate            # Windows (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
cp .env.example .env              # then set ANTHROPIC_API_KEY (and optionally TAVILY_API_KEY)
```

**CLI**

```bash
python -m research_assistant "How do MCP transports differ, and when should I use each?" -o reports/mcp_transports.md
# options: --model claude-opus-5-5  --writer-prompt strict  --max-subquestions 3
#          --max-tool-calls 3  --trace reports/trace.json  -v
```

**API**

```bash
uvicorn research_assistant.api:app --host 0.0.0.0 --port 8000
curl -X POST localhost:8000/research -H "Content-Type: application/json" \
     -d '{"question": "What is LangGraph checkpointing?"}'
```

The response is `{question, sub_questions, report, sources}`. If `RA_API_TOKEN` is set,
send it in the `X-API-Key` header.

**MCP server on its own** (for example, to use it from Claude Desktop or another MCP client):

```bash
python -m research_assistant.mcp_server     # stdio transport
```

**n8n**: see [`n8n/README.md`](n8n/README.md).

**Tests**

```bash
python -m pytest -q
```

## Screenshots

None yet. Nothing has been captured from a real run, so this section is a placeholder.
After you run the CLI or the n8n workflow with your API key, add screenshots of real
output here.

## What has actually been run

Everything below was run on the development machine. **No `ANTHROPIC_API_KEY` was
available**, so no real Claude calls have been made yet.

| Check | Result |
|---|---|
| `pytest` (30 tests: file sandbox, citations, graph wiring with Claude mocked, real MCP stdio subprocess with Claude mocked, FastAPI, eval table writer) | **30 passed** |
| MCP server smoke test over stdio, real DuckDuckGo searches (output in [`docs/mcp_smoke_test_output.txt`](docs/mcp_smoke_test_output.txt)) | 3 tools listed. Real search results came back. A `../.env.example` read attempt was rejected with `ERROR: Path escapes the corpus directory.` |
| `uvicorn` + `curl /health` | `{"status":"ok"}` |
| `curl POST /research` without an API key | HTTP 502 with the SDK's "Could not resolve authentication method" error, which is what should happen with no key set |
| n8n workflow import (`n8n import:workflow`, official Docker image) | `Successfully imported 1 workflow.` This only shows the JSON is importable. The Gmail and Slack branches were not run end-to-end (that needs credentials) |

The free DuckDuckGo backend is flaky. In testing, a query sometimes returned
"No results found", so `web_search` retries up to 3 times. Set `TAVILY_API_KEY` if
you need more reliable search.

## Eval results

**Not run yet, because no API key was available.** No scores are reported here, and none
should be added until a real run produces them.

How the eval works (`evals/run_eval.py`):
- 15 questions in `evals/questions.json`. Some are covered by the local corpus; most need the web.
- Two configs in `evals/configs.json`: same model (`claude-sonnet-5-5`), **baseline vs strict
  writer prompt**. `evals/configs_models.json` compares **Sonnet 5.5 vs Opus 5.5** instead.
- The judge (`claude-opus-5-5` by default) uses structured output to score each report 1-5 on
  **relevance, groundedness, citation quality and completeness** (rubric in `evals/rubric.md`).
  It judges groundedness against the retrieved snippets and research notes, not its own knowledge.
- Outputs go to `evals/results/<timestamp>_scores.csv`, `_summary.md` (a table of mean scores
  per config plus a per-question table) and `_reports.jsonl` (the full reports and judge
  rationales).

```bash
python -m evals.run_eval --limit 3                                   # quick smoke run
python -m evals.run_eval                                             # full 15 x 2
python -m evals.run_eval --configs evals/configs_models.json         # Sonnet vs Opus
```

Caveats to keep in mind once you have numbers: 15 questions is a small sample. An LLM judge
has known biases (it may favor longer answers or output from its own model family). Web
results change over time, so runs aren't exactly reproducible.

## Design notes

- **Why the code renumbers citations instead of the model:** models are good at citing the id
  they were shown but unreliable at keeping a numbered list consistent. With stable source ids
  plus deterministic post-processing, a citation can never point at a source that wasn't retrieved.
- **Sandbox:** paths are resolved (following symlinks) and must stay under the corpus root.
  Absolute paths, drive letters, null bytes, disallowed file types and files over 200 KB are
  rejected. Errors go back to the model as tool output rather than crashing the run.
- **MCP SDK version:** pinned to `mcp<2` because v2 renamed FastMCP to `MCPServer`.

## What I learned

_To fill in yourself, honestly, after working with the code. Possible topics:_

- [ ] Designing state and node boundaries in LangGraph
- [ ] Writing an MCP server and connecting a client over stdio
- [ ] Tool-use loops with the Claude API (tool budgets, error results, append-only history)
- [ ] Making citations trustworthy (source registry vs. letting the model number them)
- [ ] Sandboxing file access for agents
- [ ] LLM-as-judge evals: rubric design, judge bias, sample size
- [ ] Wiring an AI service into n8n (Gmail/Slack triggers, HTTP Request node)
