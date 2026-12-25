"""MCP server (stdio) exposing research tools.

Tools:
  * web_search(query, max_results)  - DuckDuckGo via `ddgs`, or Tavily if TAVILY_API_KEY is set
  * read_local_file(path)           - read a file from the sandboxed corpus/ directory
  * list_corpus_files()             - list readable files in corpus/

Run standalone:  python -m research_assistant.mcp_server
"""

from __future__ import annotations

import json
import os
import time

from mcp.server.fastmcp import FastMCP

from . import file_tools

mcp = FastMCP("research-tools")


def _search_tavily(query: str, max_results: int) -> list[dict]:
    from tavily import TavilyClient

    client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])
    resp = client.search(query=query, max_results=max_results)
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
        for r in resp.get("results", [])
    ]


def _search_ddg(query: str, max_results: int, attempts: int = 3) -> list[dict]:
    """DuckDuckGo/metasearch via `ddgs`. Free backends are flaky, so retry a few times."""
    from ddgs import DDGS

    last_exc: Exception | None = None
    results: list[dict] = []
    for i in range(attempts):
        try:
            results = DDGS().text(query, max_results=max_results)
            if results:
                break
        except Exception as exc:  # ddgs raises on "No results found" / rate limits
            last_exc = exc
        time.sleep(1.0 * (i + 1))
    if not results and last_exc is not None:
        raise last_exc
    return [
        {"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
        for r in results
    ]


def search(query: str, max_results: int = 5) -> list[dict]:
    max_results = max(1, min(int(max_results), 10))
    if os.environ.get("TAVILY_API_KEY"):
        try:
            return _search_tavily(query, max_results)
        except Exception:  # fall back to DuckDuckGo if Tavily fails
            pass
    return _search_ddg(query, max_results)


@mcp.tool()
def web_search(query: str, max_results: int = 5) -> str:
    """Search the web. Returns a JSON list of {title, url, snippet}."""
    try:
        return json.dumps(search(query, max_results), ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"error": f"search failed: {exc}"})


@mcp.tool()
def read_local_file(path: str) -> str:
    """Read a text file from the local research corpus. `path` is relative to corpus/."""
    try:
        return file_tools.read_local_file(path)
    except file_tools.SandboxError as exc:
        return f"ERROR: {exc}"


@mcp.tool()
def list_corpus_files() -> str:
    """List the files available in the local research corpus (JSON list of relative paths)."""
    return json.dumps(file_tools.list_corpus_files())


if __name__ == "__main__":
    mcp.run()  # stdio transport
