"""Teams alerts through a Teams Workflows webhook ("Post to a channel when a webhook request is received").

Posting is always a PM click: the app never posts on its own. The webhook URL comes from .env and must be a
Microsoft webhook host, so a wrong or malicious setting can't send project data anywhere else.
"""

import re
from urllib.parse import urlparse

import httpx

from . import config

ALLOWED_HOST_SUFFIXES = (
    ".logic.azure.com",  # Teams Workflows (Power Automate) webhooks
    ".api.powerplatform.com",  # newer Workflows webhook URLs
    ".webhook.office.com",  # legacy Office 365 connectors
)
_MD = re.compile(r"[\\`*_\[\]()#>|~<]")


class TeamsError(RuntimeError):
    pass


def check_url(url: str) -> str:
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host.endswith(ALLOWED_HOST_SUFFIXES):
        raise TeamsError("TEAMS_WEBHOOK_URL must be an https Teams Workflows webhook URL "
                         f"(host ending in {', '.join(ALLOWED_HOST_SUFFIXES)}).")
    return url


def text(s) -> str:
    """Teams renders markdown in card text; strip its control characters from untrusted text."""
    return _MD.sub("", str(s))


def _card(title: str, color: str, body: list[dict]) -> dict:
    return {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard", "version": "1.4",
                "body": [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "color": color,
                          "wrap": True}, *body],
            },
        }],
    }


RAG_COLOR = {"Red": "Attention", "Amber": "Warning", "Green": "Good"}


def status_card(facts: dict, narrative) -> dict:
    body = [
        {"type": "TextBlock", "text": text(narrative.headline), "wrap": True, "weight": "Bolder"},
        {"type": "TextBlock", "text": text(narrative.summary), "wrap": True},
        {"type": "FactSet", "facts": [
            {"title": "Status", "value": facts["rag"]},
            {"title": "Go-live (agreed)", "value": facts["deadline"]},
            {"title": "Go-live (projected)", "value": facts["projected_end"]},
            {"title": "Change requests awaiting client",
             "value": str(sum(c["status"] == "sent" for c in facts["change_requests"]))},
        ]},
        *[{"type": "TextBlock", "text": f"- {text(s)}", "wrap": True, "spacing": "None"} for s in narrative.next_steps],
    ]
    return _card(f"Weekly status: {text(facts['project'])}", RAG_COLOR[facts["rag"]], body)


def risk_card(project_name: str, risks: list[dict]) -> dict:
    high = [r for r in risks if r["level"] == "HIGH"]
    body = [{"type": "TextBlock", "text": f"HIGH: {text(r['text'])}", "wrap": True} for r in high]
    return _card(f"Risk alert: {text(project_name)}", "Attention", body)


def post(payload: dict, url: str | None = None) -> int:
    url = check_url(url if url is not None else config.TEAMS_WEBHOOK_URL)
    try:
        resp = httpx.post(url, json=payload, timeout=10, follow_redirects=False)
    except httpx.HTTPError as e:
        raise TeamsError(f"Could not reach Teams: {type(e).__name__}") from e
    if resp.status_code >= 300:
        raise TeamsError(f"Teams webhook returned HTTP {resp.status_code}")
    return resp.status_code
