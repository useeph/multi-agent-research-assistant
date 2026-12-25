"""FastAPI service so n8n (or anything else) can trigger research over HTTP.

Run:  uvicorn research_assistant.api:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import os

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .graph import run_research

load_dotenv()
app = FastAPI(title="Multi-Agent Research Assistant")


class ResearchRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    model: str | None = None
    writer_prompt: str = "baseline"
    max_subquestions: int = Field(default=4, ge=1, le=8)
    max_tool_calls: int = Field(default=4, ge=0, le=10)


class ResearchResponse(BaseModel):
    question: str
    sub_questions: list[str]
    report: str
    sources: list[dict]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/research", response_model=ResearchResponse)
async def research(req: ResearchRequest, x_api_key: str | None = Header(default=None)):
    expected = os.environ.get("RA_API_TOKEN")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="invalid X-API-Key")
    try:
        state = await run_research(
            req.question, model=req.model, writer_prompt=req.writer_prompt,
            max_subquestions=req.max_subquestions, max_tool_calls=req.max_tool_calls)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"research failed: {exc}") from exc
    return ResearchResponse(question=req.question, sub_questions=state.get("sub_questions", []),
                            report=state["report"], sources=state.get("sources", []))
