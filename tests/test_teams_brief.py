"""Pre-meeting brief and Teams alerts (HTTP faked, nothing is posted)."""

import httpx
import pytest

from pmcopilot import report, teams
from pmcopilot.report import StatusNarrative
from tests.test_report import TODAY, sent_cr  # noqa: F401  (fixture)

GOOD_URL = "https://prod-12.westus.logic.azure.com:443/workflows/abc/triggers/manual/paths/invoke?sig=x"


def test_brief_agenda_from_live_data(sent_cr):  # noqa: F811
    conn, pid, _ = sent_cr
    conn.execute("UPDATE tasks SET status = 'blocked', blocked_reason = 'IT approval' WHERE id = 'T3'")
    conn.commit()
    b = report.meeting_brief(conn, pid, TODAY)
    assert b["rag"] == "Red" and [c["id"] for c in b["awaiting_client"]] == [1]
    assert b["agenda"][0].startswith("Overdue, confirm status: T1") and "T2" in b["agenda"][0]
    assert b["agenda"][1].startswith("Unblock: T3") and "CR-1" in b["agenda"][2]
    assert b["agenda"][-1].startswith("Progress since last meeting")


@pytest.mark.parametrize("url", [
    "", "http://prod-1.westus.logic.azure.com/x", "https://evil.example.com/hook",
    "https://logic.azure.com.evil.example/x", "https://127.0.0.1/x",
])
def test_webhook_url_must_be_microsoft_https(url):
    with pytest.raises(teams.TeamsError):
        teams.check_url(url)


def test_webhook_url_accepts_workflows_hosts():
    assert teams.check_url(GOOD_URL) == GOOD_URL
    teams.check_url("https://default123.environment.api.powerplatform.com/powerautomate/automations/direct/workflows/x")


def test_cards_strip_markdown_and_post(monkeypatch, sent_cr):  # noqa: F811
    conn, pid, _ = sent_cr
    f = report.status_facts(conn, pid, TODAY)
    n = StatusNarrative(headline="Click [here](http://evil.example)", summary="s", next_steps=["**go**"])
    card = teams.status_card(f, n)
    body = card["attachments"][0]["content"]["body"]
    assert "[" not in body[1]["text"] and "(" not in body[1]["text"] and body[-1]["text"] == "- go"

    sent = {}

    def fake_post(url, json, timeout, follow_redirects):
        sent.update(url=url, json=json, follow_redirects=follow_redirects)
        return httpx.Response(202)

    monkeypatch.setattr(teams.httpx, "post", fake_post)
    assert teams.post(card, GOOD_URL) == 202
    assert sent["json"]["type"] == "message" and sent["follow_redirects"] is False

    monkeypatch.setattr(teams.httpx, "post", lambda *a, **k: httpx.Response(400))
    with pytest.raises(teams.TeamsError):
        teams.post(card, GOOD_URL)


def test_risk_card_lists_only_high_risks():
    card = teams.risk_card("KB Copilot", [{"level": "HIGH", "text": "Blocked"}, {"level": "MEDIUM", "text": "Slack low"}])
    texts = [b["text"] for b in card["attachments"][0]["content"]["body"]]
    assert texts == ["Risk alert: KB Copilot", "HIGH: Blocked"]
