"""The electronic workpapers as web views (AFIT, 12 Dec 2026): a run finished before the views gets them from the agent
once; the empty rows the views show are cells a person can fill; a reviewer clears and reopens the agent's review
points, each with who and when."""
import base64

import pytest

from apps.precheck import services
from apps.precheck.models import AIPrecheck

from .test_direction_drafting import make_job
from .test_guide_milestones import TOKEN, agent, api, person  # noqa: F401  (shared fixtures)
from .test_wp_agent import EWP_FIELDS, FORM, complete_as

pytestmark = pytest.mark.django_db

VIEW = {"key": "M1", "wp": "M1", "sheet": "M1", "title": "Accounts payable", "group": "Liabilities", "blocks": [], "formulas": {"K59": "-I57"},
        "recons": [{"label": "Accounts payable", "workpaper": "K59", "gl": "B1!G46", "gl_label": "Balance per GL"}], "accounts": [],
        "documents": [], "review": ["x-ap"], "notes": []}
SLOT = {"id": "s-m1-i27", "wp": "M1", "sheet": "M1", "cell": "I27", "label": "Accounts payable with GST row 27 - Gross", "value": None,
        "agent_value": None, "kind": "money", "source": "", "how": "person", "status": "empty", "note": "", "editable": True}
EXCEPTIONS = [{"id": "x-ap", "wp": "M1", "code": "ap_debit", "severity": "review", "text": "Accounts payable has a debit balance.", "next_evidence": "",
               "amount": None}]


def ewp_run(pat, issue):
    r = api(pat).post(f"/api/precheck/jobs/{issue.key}/wp-agent/", {**FORM, "agent": "ewp", "workpapers": ["M1"],
                                                                    "setup": {**FORM["setup"], "entity_type": "Company"}}, format="json")
    assert r.status_code == 201, r.data
    complete_as(r.data["run_id"], "ewp", {"status": "Prepared - review", "fields": EWP_FIELDS, "workpapers": [], "edits": [], "exceptions": EXCEPTIONS})
    return r.data["run_id"]


def test_a_run_from_before_the_views_gets_them_once(agent, monkeypatch):  # noqa: F811
    pat = person("pat")
    issue = make_job(pat, "Smith", "SmithRent")
    run_id = ewp_run(pat, issue)
    calls = []

    def fake(path, body, timeout=10):
        calls.append(path)
        assert path == "/precheck/ewp/views" and body["result"]["fields"] == EWP_FIELDS
        return {"views": [VIEW], "fields": EWP_FIELDS + [SLOT], "error": ""}

    monkeypatch.setattr(services, "_call_agent", fake)
    got = api(pat).get(f"/api/precheck/jobs/{issue.key}/wp-agent/?agent=ewp").data["latest"]["gst"]
    assert [v["key"] for v in got["views"]] == ["M1"] and any(f["id"] == "s-m1-i27" for f in got["fields"])
    api(pat).get(f"/api/precheck/jobs/{issue.key}/wp-agent/?agent=ewp")
    assert calls == ["/precheck/ewp/views"]  # kept with the run: asked once


def test_without_the_agent_the_run_still_opens(agent, monkeypatch):  # noqa: F811
    pat = person("pat")
    issue = make_job(pat, "Smith", "SmithRent")
    ewp_run(pat, issue)

    def down(path, body, timeout=10):
        raise services.AgentUnavailable("down")

    monkeypatch.setattr(services, "_call_agent", down)
    r = api(pat).get(f"/api/precheck/jobs/{issue.key}/wp-agent/?agent=ewp")
    assert r.status_code == 200 and "views" not in r.data["latest"]["gst"]


def test_an_empty_row_is_filled_and_written_to_the_workbook(agent, monkeypatch):  # noqa: F811
    pat = person("pat")
    issue = make_job(pat, "Smith", "SmithRent")
    run_id = ewp_run(pat, issue)
    run = AIPrecheck.objects.get(run_id=run_id)
    run.gst = {**run.gst, "views": [VIEW], "fields": EWP_FIELDS + [SLOT]}
    run.save(update_fields=["gst"])
    sent = []
    monkeypatch.setattr(services, "_call_agent", lambda path, body, timeout=10: sent.append(body) or {"workbook_b64": base64.b64encode(b"X").decode(),
                                                                                                     "refused": []})
    ok = api(pat).patch(f"/api/precheck/runs/{run_id}/workpaper/", {"cells": [{"id": "s-m1-i27", "value": "1,150"}]}, format="json")
    assert ok.status_code == 200, ok.data
    assert sent[0]["cells"] == [{"sheet": "M1", "cell": "I27", "kind": "money", "value": 1150.0}]
    slot = next(f for f in ok.data["gst"]["fields"] if f["id"] == "s-m1-i27")
    assert (slot["value"], slot["status"], slot["edited_by"]) == ("1150.00", "edited", "Pat")


def test_a_reviewer_clears_and_reopens_a_review_point(agent):  # noqa: F811
    pat = person("pat")
    issue = make_job(pat, "Smith", "SmithRent")
    run_id = ewp_run(pat, issue)
    url = f"/api/precheck/runs/{run_id}/workpaper/review/"
    r = api(pat).patch(url, {"id": "x-ap", "cleared": True, "note": "Supplier refund - fine"}, format="json")
    assert r.status_code == 200 and r.data["gst"]["review_state"]["x-ap"]["cleared"] is True
    assert r.data["gst"]["review_state"]["x-ap"]["by"] == "Pat" and r.data["gst"]["review_state"]["x-ap"]["note"] == "Supplier refund - fine"
    r = api(pat).patch(url, {"id": "x-ap", "cleared": False}, format="json")
    assert r.data["gst"]["review_state"]["x-ap"]["cleared"] is False
    assert api(pat).patch(url, {"id": "nope", "cleared": True}, format="json").status_code == 400
    assert api(pat).patch(url, {"id": "x-ap"}, format="json").status_code == 400
    stranger = person("sam")
    if not services.can_open_job(stranger, issue):  # the task's own access rule (today every member opens every task)
        assert api(stranger).patch(url, {"id": "x-ap", "cleared": True}, format="json").status_code == 403
