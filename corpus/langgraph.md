# Notes: LangGraph

- LangGraph is a library from the LangChain team for building stateful,
  multi-step LLM applications as graphs.
- A `StateGraph` is defined over a typed state object; nodes are functions
  that receive the current state and return partial state updates.
- Edges connect nodes (including the special START and END nodes);
  conditional edges choose the next node at runtime.
- A compiled graph can be invoked synchronously (`invoke`) or asynchronously
  (`ainvoke`), and supports checkpointing for persistence and human-in-the-loop.
