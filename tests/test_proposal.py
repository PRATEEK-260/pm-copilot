"""Proposal flow without the API: scopes are written by hand."""

from datetime import date

import pytest

from pmcopilot import config, db, proposal, sow
from pmcopilot.schemas import ProposedScope, ScopeItem

CALL = (config.SAMPLE_DIR / "discovery.txt").read_text()


def scope(**kw) -> ProposedScope:
    base = dict(
        title="Knowledge Base Copilot", client="Meridian Care Hospitals", client_contact="Priya",
        summary="A Copilot in Teams that answers staff HR and IT questions.",
        in_scope=[ScopeItem(text="Connect up to three SharePoint sites as knowledge sources.",
                            source_quote="so three sites in total"),
                  ScopeItem(text="Publish the agent to Microsoft Teams for all staff.",
                            source_quote="publish it to Teams for all staff")],
        exclusions=[ScopeItem(text="Integration with ServiceNow or any ticketing system.",
                              source_quote="ServiceNow stays out of phase one")],
        assumptions=[ScopeItem(text="The client provides the site list and read access by day 3.",
                               source_quote="read access by day three")],
        start_date="2026-12-07", working_days=10, open_questions=["Knowledge transfer format"],
    )
    base.update(kw)
    return ProposedScope(**base)


def test_lines_must_quote_the_call():
    assert proposal.check(scope(), [CALL])["ungrounded"] == []
    made_up = scope(in_scope=[ScopeItem(text="Build a mobile app.", source_quote="we also want a mobile app")])
    result = proposal.check(made_up, [CALL])
    assert result["ungrounded"] == ["Build a mobile app."] and result["warnings"]


def test_weekend_start_is_flagged():
    assert any("weekend" in w for w in proposal.check(scope(start_date="2026-12-05"), [CALL])["warnings"])


def test_go_live_and_rendered_sow_parse_back():
    assert proposal.go_live(scope()) == date(2026, 12, 18)
    meta, clauses = sow.parse_sow(proposal.render_sow(scope()))
    assert meta["go-live date"] == "2026-12-18" and meta["start date"] == "2026-12-07"
    types = {c.clause_no: c.type for c in clauses}
    assert types["2.1"] == "in_scope" and types["3.1"] == "exclusion" and types["4.1"] == "assumption"


def test_diff_shows_added_and_removed_lines():
    v2 = scope(in_scope=[ScopeItem(text="Connect up to four SharePoint sites as knowledge sources.",
                                   source_quote="please connect four sites"),
                         scope().in_scope[1]])
    d = proposal.diff(scope(), v2)
    assert d["in_scope"]["added"] == ["Connect up to four SharePoint sites as knowledge sources."]
    assert d["in_scope"]["removed"] == ["Connect up to three SharePoint sites as knowledge sources."]
    assert d["exclusions"] == {"added": [], "removed": []}


def test_email_lists_scope_and_changes():
    subject, body = proposal.email(scope(), 2, {"in_scope": {"added": ["X line"], "removed": ["Y line"]}})
    assert subject == "Proposed scope: Knowledge Base Copilot (v2)"
    assert "Hi Priya," in body and "+ X line" in body and "- Y line" in body and "go-live 2026-12-18" in body


def test_send_reply_revise_approve_sign():
    conn = db.connect(":memory:")
    assert proposal.save_version(conn, scope()) == 1
    proposal.send(conn, 1, *proposal.email(scope(), 1))
    proposal.record_reply(conn, 1, "Please connect four sites.", approved=False)
    with pytest.raises(ValueError):
        proposal.sign(conn, 1)  # not approved
    assert proposal.save_version(conn, scope(working_days=11)) == 2
    proposal.send(conn, 2, *proposal.email(scope(working_days=11), 2))
    proposal.record_reply(conn, 2, "Approved.", approved=True)
    pid = proposal.sign(conn, 2)
    p = db.rows(conn, "SELECT * FROM projects WHERE id = ?", (pid,))[0]
    assert p["name"] == "Knowledge Base Copilot" and p["original_deadline"] == "2026-12-21"
    log = db.rows(conn, "SELECT kind, direction FROM client_log ORDER BY id")
    assert [(r["kind"], r["direction"]) for r in log] == [
        ("proposal", "to_client"), ("proposal_reply", "from_client"), ("proposal", "to_client"), ("proposal_reply", "from_client")]
    assert [v["status"] for v in proposal.versions(conn)] == ["revision_requested", "approved"]
