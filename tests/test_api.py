from fastapi.testclient import TestClient

from research_assistant import api


def test_research_endpoint(monkeypatch):
    async def fake_run(question, **kw):
        return {"sub_questions": ["s"], "report": f"# {question}", "sources": []}

    monkeypatch.setattr(api, "run_research", fake_run)
    monkeypatch.delenv("RA_API_TOKEN", raising=False)
    client = TestClient(api.app)
    r = client.post("/research", json={"question": "What is MCP?"})
    assert r.status_code == 200
    assert r.json()["report"] == "# What is MCP?"


def test_research_endpoint_token(monkeypatch):
    async def fake_run(question, **kw):
        return {"sub_questions": [], "report": "ok", "sources": []}

    monkeypatch.setattr(api, "run_research", fake_run)
    monkeypatch.setenv("RA_API_TOKEN", "secret")
    client = TestClient(api.app)
    assert client.post("/research", json={"question": "abc"}).status_code == 401
    assert client.post("/research", json={"question": "abc"},
                       headers={"X-API-Key": "secret"}).status_code == 200


def test_health():
    assert TestClient(api.app).get("/health").json() == {"status": "ok"}
