# Notes: Model Context Protocol (MCP)

- MCP is an open protocol, introduced by Anthropic in November 2024, for
  connecting LLM applications to external tools and data sources.
- An MCP *server* exposes capabilities such as tools, resources and prompts;
  an MCP *client* (inside a host application) connects to servers and makes
  those capabilities available to the model.
- Messages use JSON-RPC 2.0. Common transports are stdio (server runs as a
  local subprocess) and HTTP-based transports for remote servers.
- Official SDKs exist for several languages, including Python and TypeScript.
  The Python SDK ships a high-level server API (FastMCP in 1.x) where a tool
  is a decorated Python function whose type hints become the input schema.
