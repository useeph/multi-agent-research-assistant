"""Generates n8n/research_workflow.json (kept as a script so the JSON stays valid)."""
import json
from pathlib import Path

API = "={{ $env.RESEARCH_API_URL || 'http://host.docker.internal:8000' }}/research"


def http_node(name, pos, question_expr):
    return {
        "parameters": {
            "method": "POST",
            "url": API,
            "sendHeaders": True,
            "headerParameters": {"parameters": [
                {"name": "X-API-Key", "value": "={{ $env.RA_API_TOKEN || '' }}"}]},
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ JSON.stringify({ question: " + question_expr + ", max_subquestions: 4 }) }}",
            "options": {"timeout": 600000},
        },
        "name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos,
    }


nodes = [
    # ---- Gmail branch ----
    {
        "parameters": {
            "pollTimes": {"item": [{"mode": "everyMinute"}]},
            "simple": False,
            "filters": {"q": "subject:\"[research]\" is:unread"},
            "options": {},
        },
        "name": "Gmail Trigger", "type": "n8n-nodes-base.gmailTrigger", "typeVersion": 1.2,
        "position": [0, 0],
        "credentials": {"gmailOAuth2": {"id": "REPLACE_ME", "name": "Gmail account"}},
    },
    {
        "parameters": {"assignments": {"assignments": [
            {"id": "q", "name": "question", "type": "string",
             "value": "={{ ($json.subject || '').replace('[research]', '').trim() + '\n' + ($json.text || '').trim() }}"},
            {"id": "m", "name": "messageId", "type": "string", "value": "={{ $json.id }}"},
        ]}, "options": {}},
        "name": "Extract question (Gmail)", "type": "n8n-nodes-base.set", "typeVersion": 3.4,
        "position": [220, 0],
    },
    http_node("POST /research (Gmail)", [440, 0], "$json.question"),
    {
        "parameters": {
            "operation": "reply",
            "messageId": "={{ $('Extract question (Gmail)').item.json.messageId }}",
            "emailType": "text",
            "message": "={{ $json.report }}",
            "options": {},
        },
        "name": "Reply with report (Gmail)", "type": "n8n-nodes-base.gmail", "typeVersion": 2.1,
        "position": [660, 0],
        "credentials": {"gmailOAuth2": {"id": "REPLACE_ME", "name": "Gmail account"}},
    },
    # ---- Slack branch (alternative trigger) ----
    {
        "parameters": {"trigger": ["app_mention"], "watchWorkspace": True, "options": {}},
        "name": "Slack Trigger", "type": "n8n-nodes-base.slackTrigger", "typeVersion": 1,
        "position": [0, 300],
        "credentials": {"slackApi": {"id": "REPLACE_ME", "name": "Slack account"}},
    },
    {
        "parameters": {"assignments": {"assignments": [
            {"id": "q", "name": "question", "type": "string",
             "value": "={{ ($json.text || '').replace(/<@[^>]+>/g, '').trim() }}"},
            {"id": "c", "name": "channel", "type": "string", "value": "={{ $json.channel }}"},
            {"id": "t", "name": "thread_ts", "type": "string", "value": "={{ $json.thread_ts || $json.ts }}"},
        ]}, "options": {}},
        "name": "Extract question (Slack)", "type": "n8n-nodes-base.set", "typeVersion": 3.4,
        "position": [220, 300],
    },
    http_node("POST /research (Slack)", [440, 300], "$json.question"),
    {
        "parameters": {
            "resource": "message", "operation": "post", "select": "channel",
            "channelId": {"__rl": True, "mode": "id",
                          "value": "={{ $('Extract question (Slack)').item.json.channel }}"},
            "text": "={{ $json.report }}",
            "otherOptions": {"thread_ts": {"replyValues": {
                "thread_ts": "={{ $('Extract question (Slack)').item.json.thread_ts }}"}}},
        },
        "name": "Reply in thread (Slack)", "type": "n8n-nodes-base.slack", "typeVersion": 2.3,
        "position": [660, 300],
        "credentials": {"slackApi": {"id": "REPLACE_ME", "name": "Slack account"}},
    },
]


def link(a, b):
    return {a: {"main": [[{"node": b, "type": "main", "index": 0}]]}}


connections = {}
for a, b in [
    ("Gmail Trigger", "Extract question (Gmail)"),
    ("Extract question (Gmail)", "POST /research (Gmail)"),
    ("POST /research (Gmail)", "Reply with report (Gmail)"),
    ("Slack Trigger", "Extract question (Slack)"),
    ("Extract question (Slack)", "POST /research (Slack)"),
    ("POST /research (Slack)", "Reply in thread (Slack)"),
]:
    connections.update(link(a, b))

workflow = {
    "name": "Multi-Agent Research Assistant (Gmail / Slack)",
    "nodes": nodes,
    "connections": connections,
    "active": False,
    "settings": {"executionOrder": "v1"},
    "pinData": {},
    "meta": {"templateCredsSetupCompleted": False},
}

out = Path(__file__).with_name("research_workflow.json")
out.write_text(json.dumps(workflow, indent=2) + "\n", encoding="utf-8")
print(f"wrote {out}")
