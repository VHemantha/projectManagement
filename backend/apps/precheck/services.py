"""Starting a pre-check, receiving its events, and shaping what the job card shows."""
import json
import re
import urllib.error
import urllib.request
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.live.broadcast import notify

from . import review as review_record
from .models import CARD_PATH_ROLES, PRECHECK_TYPES, AIEvidence, AIFeedback, AIFinding, AIPrecheck, DirectionItem, ModelRun

MAX_PROGRESS_EVENTS = 60


def can_open_job(user, issue) -> bool:
    """Who may run or see a job's pre-check: exactly who may open the job. In AFIT Connect
    today every signed-in member can open every job; if job access is ever restricted, change
    it here and the pre-check follows."""
    return bool(user and user.is_authenticated)


def client_scope(issue) -> str:
    """The boundary the agent keeps documents inside. A job in a client's workspace belongs to
    that client; an internal workspace is its own boundary."""
    project = issue.project
    return f"client-{project.client_id}" if project.client_id else f"workspace-{project.id}"


# location (AFIT, 20 Nov 2026): where the client is, free text ("Auckland"), for the pre-check policies set for a location.
SETTING_KEYS = ("entity_type", "year_start", "year_end", "xero_complete", "ird_access", "related_records", "location")
# The entity types AFIT sets on a task (27 Oct 2026).
ENTITY_TYPES = [("trust", "Trust"), ("close_company", "Close Company"), ("ltc", "LTC"), ("sole_trader", "Sole Trader"),
                ("partnership", "Partnership"), ("body_corporate", "Body Corporate")]


def previous_requests(issue) -> list[dict]:
    """The requests of the last finished pre-check: the next one checks whether each has arrived."""
    latest = issue.prechecks.filter(kind=AIPrecheck.Kind.PRECHECK, status__in=["complete", "partial"]).order_by("-created_at").first()
    rows = ((latest.precheck or {}).get("requests") or []) if latest else []
    return [{"group": r.get("group", ""), "item": r.get("item", "")} for r in rows if r.get("item")][:60]


def last_precheck(issue) -> dict | None:
    latest = issue.prechecks.filter(kind=AIPrecheck.Kind.PRECHECK, status__in=["complete", "partial"]).order_by("-created_at").first()
    if not latest or not latest.precheck:
        return None
    p = latest.precheck
    return {"business_nature": {"label": (p.get("business_nature") or {}).get("label", "")},
            "requests": [{"group": r.get("group", ""), "item": r.get("item", "")} for r in p.get("requests") or []][:60],
            "preparer_notes": [{"text": n.get("text", "")} for n in p.get("preparer_notes") or []][:20]}


MAX_ROLLED_FORWARD = 20


def rolled_forward(issue) -> list[dict]:
    """What the client's earlier guide handed on to this year: its roll-forward list, the events it
    could not confirm and the checks it left open. From the latest guide of the same client's most
    recent earlier task (never another client's); next year's guide must take up each one."""
    from apps.issues.models import Issue

    project = issue.project
    scope = Issue.objects.filter(project__client_id=project.client_id) if project.client_id else Issue.objects.filter(project=project)
    run = (AIPrecheck.objects.filter(issue__in=scope.exclude(pk=issue.pk).filter(created_at__lt=issue.created_at), kind=AIPrecheck.Kind.GUIDE,
                                     status__in=[AIPrecheck.Status.COMPLETE, AIPrecheck.Status.PARTIAL])
           .select_related("issue").order_by("-issue__created_at", "-created_at").first())
    g = (run.guide or {}) if run else {}
    if g.get("format") != 2:
        return []
    base = {"from": run.issue.key, "period": (g.get("snapshot") or {}).get("period", "")[:120]}
    rows = [{**base, "kind": "roll_forward", "item": r.get("item", ""), "why": r.get("why", "")} for r in g.get("roll_forward") or []]
    rows += [{**base, "kind": "open_event", "item": e.get("event", "")} for e in g.get("events") or [] if e.get("status") == "suspected"]
    rows += [{**base, "kind": "open_check", "item": c.get("check", "")} for c in g.get("checklist") or [] if c.get("status") == "open"]
    seen, out = set(), []
    for r in rows:
        key = r["item"].strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append({**r, "item": r["item"][:300], **({"why": r["why"][:200]} if r.get("why") else {})})
    return out[:MAX_ROLLED_FORWARD]


def answer_dict(a) -> dict:
    return {"id": a.id, "question": a.question, "answer": a.answer, "answered_by": a.answered_by.display_name if a.answered_by else "",
            "answered_at": a.answered_at}


def team_scope(issue) -> str:
    """The Workspace (team) a task sits in: its client's team, else its project's main team."""
    project = issue.project
    team_id = (project.client.team_id if project.client_id else None) or project.primary_team_id
    return f"team-{team_id}" if team_id else ""


def setup_for(issue) -> dict:
    folder = getattr(issue, "drive_folder", None)
    items = list(issue.direction_items.all())
    missing = []
    if not folder:
        missing.append("drive_folder")
    if not items:
        missing.append("direction_note")
    return {
        "drive_folder_url": folder.folder_url if folder else "",
        "drive_folder_id": folder.folder_id if folder else "",
        "precheck_type": folder.precheck_type if folder else "auto",
        "key_paths": {role: (folder.key_paths or {}).get(role, "") if folder else "" for role in CARD_PATH_ROLES},
        "settings": {k: (folder.accountant_settings or {}).get(k, "") if folder else "" for k in SETTING_KEYS},
        "entity_types": [{"value": v, "label": label} for v, label in ENTITY_TYPES],
        "precheck_types": [{"value": v, "label": label} for v, label in PRECHECK_TYPES],
        "direction_items": [{"id": i.ref, "text": i.text, "origin": i.origin, "reason": i.reason, "basis": i.basis} for i in items],
        "missing": missing,
        # Only the folder is needed to run: with no Direction Note the AI drafts one first.
        "ready": "drive_folder" not in missing,
    }


HISTORY_LIMIT = 25
_DECISION_ORDER = {"accepted": 0, "needs_clarification": 1, "none": 2, "rejected": 3, "not_applicable": 3}


def history_for(issue) -> dict:
    """What the AI may learn from when it drafts this job's Direction Note: the same client's
    other jobs (their Direction Note items, the open findings of their latest pre-check, and
    what people decided about those findings), plus this job's own last run. Never another
    client: the scope is the job's client, or its workspace when it has no client."""
    from apps.issues.models import Issue

    project = issue.project
    scope = Issue.objects.filter(project__client_id=project.client_id) if project.client_id else Issue.objects.filter(project=project)
    others = scope.exclude(pk=issue.pk)

    items: dict[str, dict] = {}
    for item in DirectionItem.objects.filter(issue__in=others):
        row = items.setdefault(item.text.lower(), {"text": item.text, "used": 0, "not_addressed": 0})
        row["used"] += 1

    findings, jobs_seen = [], set(DirectionItem.objects.filter(issue__in=others).values_list("issue_id", flat=True))
    finished = [AIPrecheck.Status.COMPLETE, AIPrecheck.Status.PARTIAL]
    runs = (
        AIPrecheck.objects.filter(issue__in=scope, kind=AIPrecheck.Kind.PRECHECK, status__in=finished)
        .order_by("issue_id", "-created_at")
        .prefetch_related("findings__feedback")
    )
    latest: dict[int, AIPrecheck] = {}
    for run in runs:
        latest.setdefault(run.issue_id, run)
    for issue_id, run in latest.items():
        own = issue_id == issue.pk
        if not own:
            jobs_seen.add(issue_id)
            for d in run.direction_items:
                if not d.get("addressed") and d.get("text", "").lower() in items:
                    items[d["text"].lower()]["not_addressed"] += 1
        for f in run.findings.all():
            if f.status == "addressed":
                continue
            decision = current_disposition(f)
            findings.append({
                "title": f.title, "area": f.area, "severity": f.severity,
                "decision": decision["disposition"] if decision else "none",
                "where": "this job, last run" if own else "an earlier job",
            })
    findings.sort(key=lambda f: (_DECISION_ORDER[f["decision"]], f["title"]))
    return {
        "past_items": sorted(items.values(), key=lambda r: (-r["used"], r["text"]))[:HISTORY_LIMIT],
        "past_findings": findings[:HISTORY_LIMIT],
        "jobs_seen": len(jobs_seen),
    }


MAX_LESSONS = 40  # in one run's prompt (the agent picks them by fit)
# How many lessons a task can be offered for the agent to choose from: every one of this client's,
# then the wider ones that fit its type of check and entity type.
MAX_LESSON_CANDIDATES = 300


def lesson_dict(lesson) -> dict:
    return {"id": lesson.id, "scope": lesson.scope, "scope_label": lesson.get_scope_display(), "status": lesson.status, "kind": lesson.kind,
            "precheck_type": lesson.precheck_type, "precheck_type_label": dict(PRECHECK_TYPES).get(lesson.precheck_type, "Every type of check"),
            "entity_type": lesson.entity_type, "entity_label": dict(ENTITY_TYPES).get(lesson.entity_type, "Any entity"), "item": lesson.item, "note": lesson.note, "source": lesson.source,
            "rule": {"title": lesson.rule_title, "when": lesson.rule_when, "do": lesson.rule_do, "why": lesson.rule_why} if lesson.rule_do else None,
            "drafting": lesson.drafting, "client_scope": lesson.client_scope, "project_scope": lesson.project_scope, "team_scope": lesson.team_scope,
            "created_by": lesson.created_by.display_name if lesson.created_by else "",
            "created_at": lesson.created_at, "task": lesson.issue.key if lesson.issue_id else ""}


def lessons_for(issue) -> list[dict]:
    """The lessons a pre-check of this task may apply: this client's own (also those still waiting
    to apply more widely), and the project's, workspace's and firm-wide ones a lead or admin
    approved. Wider ones must fit the task: its type of check, when the task fixes one, and its
    entity type, when set ("" on a lesson means any). The agent then picks, by meaning, the ones
    that bear on this job (AFIT, 29 Oct 2026): so a rule taught once is found the next time the
    same kind of check comes up, however many lessons there are."""
    from django.db.models import Q

    from .models import PrecheckLesson

    mine, team = client_scope(issue), team_scope(issue)
    setup = setup_for(issue)
    nature = setup["precheck_type"] if setup["precheck_type"] != "auto" else ""
    if not nature:  # decided by the AI: what its last run found (none yet: every type, picked by meaning)
        last = issue.prechecks.filter(status__in=["complete", "partial"]).exclude(precheck_type__in=["", "auto"]).order_by("-created_at").first()
        nature = last.precheck_type if last else ""
    entity = setup["settings"].get("entity_type", "")
    fits = Q(entity_type="") | Q(entity_type=entity) if entity else Q(entity_type="")
    if nature:
        fits &= Q(precheck_type="") | Q(precheck_type=nature)
    wider = Q(scope="project", project_scope=f"project-{issue.project_id}") | Q(scope="firm")
    if team:
        wider |= Q(scope="team", team_scope=team)
    qs = PrecheckLesson.objects.filter(
        Q(client_scope=mine, status__in=["active", "pending"]) | (wider & fits & Q(status="active"))
    ).exclude(status="disabled").select_related("created_by", "issue").order_by("-created_at")[:MAX_LESSON_CANDIDATES]
    own = [lesson for lesson in qs if lesson.client_scope == mine]
    return [lesson_dict(lesson) for lesson in own + [lesson for lesson in qs if lesson.client_scope != mine]]


def can_add_rules(user) -> bool:
    """Who may add an AI rule for every client, or approve one: an organisation admin (the CEO
    included) or a lead of any workspace. Anyone else may propose one; it waits for them."""
    from apps.teams.models import TeamMembership

    return bool(user and user.is_authenticated and (user.is_staff or TeamMembership.objects.filter(user=user, role="lead").exists()))


def add_rule(user, *, kind: str, item: str, note: str, precheck_type: str = "", entity_type: str = ""):
    """A rule for a type of check, not from any one task (the AI rules page): firm-wide, active at
    once from a lead or admin, else waiting for one. The AI drafts it as a rule like any lesson."""
    from .models import PrecheckLesson

    approver = can_add_rules(user)
    lesson = PrecheckLesson.objects.create(
        client_scope="", scope="firm", status="active" if approver else "pending", kind=kind, item=item[:300], note=note[:1000],
        precheck_type=precheck_type, entity_type=entity_type, created_by=user, source="library",
        decided_by=user if approver else None, decided_at=timezone.now() if approver else None,
    )
    draft_rule(lesson)
    return lesson


def can_approve_lessons(user, issue) -> bool:
    """A lead or an admin: staff, the project's lead or admin, or a lead of its workspace."""
    from apps.projects.permissions import can_manage_project
    from apps.teams.models import TeamMembership

    project = issue.project
    if user.is_staff or can_manage_project(user, project):
        return True
    return bool(project.primary_team_id) and TeamMembership.objects.filter(team_id=project.primary_team_id, user=user, role="lead").exists()


def policies_for(issue) -> list[dict]:
    from .policies import policies_for as applying

    return applying(issue)


def job_payload(issue) -> dict:
    """What the agent's load_job node reads: the job card, its Direction Note items, the Drive
    folder and the client boundary. Approved knowledge is not built yet, so none is in scope."""
    setup = setup_for(issue)
    project = issue.project
    return {
        "job_id": str(issue.id),
        "key": issue.key,
        "title": issue.summary,
        "status": issue.status.name,
        "workspace": project.name,
        "client_id": client_scope(issue),
        # The card's place, for the knowledge store's tags: Workspace (team) > Sub-workspace
        # (client_id, the vendor) > Project > Task.
        "team_id": team_scope(issue),
        "project_id": f"project-{project.id}",
        "client_name": project.client.name if project.client_id else project.name,
        "drive_folder_id": setup["drive_folder_id"],
        "precheck_type": setup["precheck_type"],
        "key_paths": {role: path for role, path in setup["key_paths"].items() if path},
        "settings": {k: v for k, v in setup["settings"].items() if v},
        # Continuity: what the last pre-check asked for, and what the accountant has answered.
        "previous_requests": previous_requests(issue),
        # For the preparation guide: what the latest pre-check found.
        "last_precheck": last_precheck(issue),
        # For the preparation guide: what the client's earlier guide rolled forward to this year.
        "rolled_forward": rolled_forward(issue),
        "accountant_answers": [{"question": a.question, "answer": a.answer} for a in issue.accountant_answers.all()[:60]],
        "lessons": lessons_for(issue),
        # The task's client group (e.g. "Lummis group"), and the pre-check policies that apply to it - its
        # client's, its group's, its location's and every task's - which every point is checked against
        # (AFIT, 20 Nov 2026).
        "group": issue.group,
        "policies": policies_for(issue),
        # For a review round: the preparer's assumptions and every finding with the reviewer's response.
        "review": review_record.payload(issue),
        "direction_items": setup["direction_items"],
        # Staff's special notes to the agents on this task, which they follow (AFIT, 13 Nov 2026).
        "special_notes": [{"id": n["id"], "text": n["text"], "by": n["by"], "agents": n["agents"]} for n in agent_notes(issue)],
        "history": history_for(issue),
        "knowledge_ids": [],
        # What each agent last concluded, for Ask to search (AFIT, 10 Nov 2026): kept in the agent's
        # knowledge store as it finishes, and brought in step from here when a question is asked.
        **latest_results(issue),
    }


MAX_AGENT_NOTES = 20


def agent_note_dict(n) -> dict:
    return {"id": n.id, "text": n.text, "agents": list(n.agents or []), "by": n.created_by.display_name if n.created_by else "",
            "by_id": n.created_by_id, "created_at": n.created_at}


def agent_notes(issue) -> list[dict]:
    return [agent_note_dict(n) for n in issue.agent_notes.select_related("created_by")[:MAX_AGENT_NOTES]]


def latest_results(issue) -> dict:
    """The latest finished pre-check, preparation guide and WP Agent reconciliations (GST, wages, ICA), in full."""
    done = issue.prechecks.filter(status__in=[AIPrecheck.Status.COMPLETE, AIPrecheck.Status.PARTIAL]).order_by("-created_at")
    pre = done.filter(kind=AIPrecheck.Kind.PRECHECK).only("precheck").first()
    guide = done.filter(kind=AIPrecheck.Kind.GUIDE).only("guide").first()
    wp = {k: done.filter(kind=k).only("gst").first() for k in AIPrecheck.WP_KINDS}
    return {"last_precheck_result": (pre.precheck or {}) if pre else {}, "last_guide": (guide.guide or {}) if guide else {},
            **{f"last_{k}": (r.gst or {}) if r else {} for k, r in wp.items()}}


_BULLET = re.compile(r"^\s*(?:[-•*–·▪>]|\d{1,2}[.)]|[a-zA-Z][.)])\s+")


def clean_direction_lines(texts: list[str]) -> list[str]:
    """A Direction Note pasted from a document arrives one line per item. Put it back together:
    a line starting in lower case continues the one above, a heading ending in ":" leads each
    bullet under it, and bullet marks are dropped. (The agent applies the same rule to items
    saved before this existed.)"""
    out: list[dict] = []
    heading = ""
    for raw in texts:
        raw = " ".join(str(raw).split())
        bulleted = bool(_BULLET.match(raw))
        text = _BULLET.sub("", raw).strip()
        if not text:
            continue
        if out and not bulleted and not text.endswith(":") and text[0].islower() and not out[-1]["heading"]:
            out[-1]["text"] += " " + text
            continue
        if text.endswith(":"):
            heading = text.rstrip(":").strip()
            out.append({"text": heading, "heading": True, "used": False})
            continue
        if not bulleted:
            heading = ""
        if heading and bulleted:
            next(h for h in reversed(out) if h["heading"])["used"] = True
            text = f"{heading}: {text}"
        out.append({"text": text, "heading": False, "used": False})
    return [i["text"] for i in out if not (i["heading"] and i["used"])]


def save_direction_items(issue, texts: list[str], user) -> None:
    """Replace the job's Direction Note items, keeping the ref (and, for AI-drafted items, the
    origin and reason) of any item whose text is unchanged so earlier runs still line up. An
    item a person rewrites becomes their own."""
    texts = clean_direction_lines(texts)
    existing = {i.text: i for i in issue.direction_items.all()}
    used = {i.ref for i in existing.values()}
    next_number = max([int(r[1:]) for r in used if r[1:].isdigit()] + [0]) + 1
    keep = []
    for order, text in enumerate(texts):
        item = existing.get(text)
        if item is None:
            item = DirectionItem(issue=issue, ref=f"D{next_number}", text=text, created_by=user)
            next_number += 1
        item.order = order
        item.save()
        keep.append(item.pk)
    issue.direction_items.exclude(pk__in=keep).delete()


class AgentUnavailable(Exception):
    pass


def _call_agent(path: str, body: dict, timeout: int = 10) -> dict:
    request = urllib.request.Request(
        settings.PRECHECK_AGENT_URL.rstrip("/") + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Precheck-Token": settings.PRECHECK_SERVICE_TOKEN},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed, configured URL
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            try:
                detail = json.loads(exc.read() or b"{}").get("detail", "")
            except ValueError:
                detail = ""
            raise AgentRefused(detail or "The agent refused the request.") from exc
        raise AgentUnavailable(str(exc)) from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise AgentUnavailable(str(exc)) from exc


class AgentRefused(Exception):
    """The agent understood the request and said no (shown to the person as it is)."""


def ensure_ewp_views(run: AIPrecheck) -> None:
    """The workpapers' web views (12 Dec 2026) for a run finished before they existed: the agent lays each workpaper out
    as its sheet and adds the empty input cells the views show. Quietly skipped if the agent can't be reached - the
    screen then shows the cell list, as before."""
    g = run.gst or {}
    if run.kind != AIPrecheck.Kind.EWP or g.get("views") or not run.workbook or run.status not in (AIPrecheck.Status.COMPLETE, AIPrecheck.Status.PARTIAL):
        return
    try:
        out = _call_agent("/precheck/ewp/views", {"result": g}, timeout=60)
    except (AgentUnavailable, AgentRefused):
        return
    if not out.get("views"):
        return
    run.gst = {**g, "views": out["views"], "fields": out.get("fields") or g.get("fields") or []}
    run.save(update_fields=["gst"])


def set_review_point(run: AIPrecheck, point_id: str, cleared: bool, user, note: str = "") -> dict:
    """A reviewer clears (or reopens) one of the agent's review points on a workpaper (12 Dec 2026): kept with the run,
    with who did it and when; the point itself stays as the agent wrote it."""
    from django.utils import timezone

    g = dict(run.gst or {})
    if point_id not in {x.get("id") for x in g.get("exceptions") or []}:
        raise ValueError("There's no such review point on this run.")
    state = dict(g.get("review_state") or {})
    state[point_id] = {"cleared": bool(cleared), "by": user.display_name or user.username, "at": timezone.now().isoformat(), "note": note[:500]}
    g["review_state"] = state
    run.gst = g
    run.save(update_fields=["gst"])
    return state[point_id]


def apply_workpaper_edits(run: AIPrecheck, edits: list[dict], user) -> dict:
    """An accountant's corrections to the electronic workpapers (16 Nov 2026): only the cells the agent
    filled (its fields) can be changed; the agent writes them into the workbook's input cells (the
    template's formulas and macros are never touched), and every change is logged with who made it."""
    import base64
    from decimal import Decimal, InvalidOperation

    from django.utils import timezone

    g = dict(run.gst or {})
    fields = {f["id"]: dict(f) for f in g.get("fields") or []}
    cells, changes, errors = [], [], {}
    for e in edits:
        f = fields.get(str(e.get("id", "")))
        if f is None or not f.get("editable", True):
            errors[str(e.get("id", ""))] = "This cell can't be edited here."
            continue
        raw = e.get("value")
        value = None if raw in (None, "") else raw
        if value is not None and f["kind"] in ("money", "number", "percent"):
            try:
                value = str(Decimal(str(value).replace(",", "").replace("$", "").strip()).quantize(Decimal("0.01")))
            except (InvalidOperation, ValueError):
                errors[f["id"]] = f"{f['label']}: enter a number."
                continue
        elif value is not None and f["kind"] == "date":
            from datetime import date

            try:
                value = date.fromisoformat(str(value)[:10]).isoformat()
            except ValueError:
                errors[f["id"]] = f"{f['label']}: enter a date (YYYY-MM-DD)."
                continue
        elif value is not None:
            value = str(value)[:500]
        if str(value) == str(f.get("value")):
            continue
        cells.append({"sheet": f["sheet"], "cell": f["cell"], "kind": f["kind"],
                      "value": float(value) if value is not None and f["kind"] in ("money", "number", "percent") else value})
        changes.append((f, value))
    if errors:
        return {"errors": errors}
    if not changes:
        return {"changed": 0}
    out = _call_agent("/precheck/ewp/apply", {"workbook_b64": base64.b64encode(bytes(run.workbook)).decode(), "cells": cells}, timeout=90)
    refused = {(r["sheet"], r["cell"]): r.get("reason", "") for r in out.get("refused") or []}
    now = timezone.now().isoformat()
    who = user.display_name or user.username
    log = list(g.get("edits") or [])
    for f, value in changes:
        if (f["sheet"], f["cell"]) in refused:
            errors[f["id"]] = f"{f['label']}: {refused[(f['sheet'], f['cell'])]}"
            continue
        log.append({"at": now, "by": who, "id": f["id"], "sheet": f["sheet"], "cell": f["cell"], "label": f["label"], "from": f.get("value"), "to": value})
        fields[f["id"]].update(value=value, edited_by=who, edited_at=now, status="edited")
    g["fields"] = [fields[f["id"]] if f["id"] in fields else f for f in g.get("fields") or []]
    g["edits"] = log[-500:]
    run.gst = g
    run.workbook = base64.b64decode(out["workbook_b64"])
    run.save(update_fields=["gst", "workbook"])
    return {"changed": len(changes) - len(errors), "errors": errors}


def start_run(issue, user, kind: str = AIPrecheck.Kind.PRECHECK, options: dict | None = None) -> AIPrecheck:
    """Create the run and ask the agent to start. Returns at once; results arrive as events.
    kind "draft" only drafts the Direction Note; it does not verify anything. kind "gst" is the WP
    Agent's GST reconciliation, with its options (Drive links, job settings, choices)."""
    run = AIPrecheck.objects.create(run_id=uuid.uuid4().hex, issue=issue, requested_by=user, kind=kind, options=options or {})
    try:
        body = {"job_id": str(issue.id), "run_id": run.run_id}
        if kind == AIPrecheck.Kind.DRAFT:
            body["mode"] = "draft"
        elif kind == AIPrecheck.Kind.REVIEW:
            body["mode"] = "review"
        elif kind == AIPrecheck.Kind.GUIDE:
            body["mode"] = "guide"
        elif kind in AIPrecheck.WP_KINDS:  # the WP Agent: gst, wages or ica
            body["mode"], body["options"] = str(kind), options or {}
        _call_agent("/precheck/runs", body)
    except AgentUnavailable:
        run.status = AIPrecheck.Status.FAILED
        run.failure_reason = "The pre-check service is not reachable right now. Nothing was checked. Please try again shortly."
        run.finished_at = timezone.now()
        run.save()
    _announce(run)
    return run


def expire_stale(issue) -> int:
    """Runs, questions and rule drafts that never reported back (the agent restarted, crashed or
    lost the result) are marked failed after a time limit, so the task is never stuck waiting and
    a new run can start. Returns how many were expired."""
    from .models import PrecheckLesson

    now = timezone.now()
    run_minutes, question_minutes = settings.PRECHECK_STALE_RUN_MINUTES, settings.PRECHECK_STALE_QUESTION_MINUTES
    n = issue.prechecks.filter(status=AIPrecheck.Status.RUNNING, created_at__lt=now - timedelta(minutes=run_minutes)).update(
        status=AIPrecheck.Status.FAILED, finished_at=now,
        failure_reason=f"The AI did not finish within {run_minutes} minutes, so it was stopped. It was probably interrupted "
                       "(for example the AI service restarted). Nothing was changed. Please run it again.")
    n += issue.assistant_questions.filter(status="pending", created_at__lt=now - timedelta(minutes=question_minutes)).update(
        status="failed", answered_at=now, failure_reason=f"The AI did not answer within {question_minutes} minutes. Please ask again.")
    n += PrecheckLesson.objects.filter(issue=issue, drafting="drafting", created_at__lt=now - timedelta(minutes=question_minutes)).update(
        drafting="failed")
    return n


def stop_run(run: AIPrecheck, user) -> bool:
    """A person stops a run. It is marked failed at once, so the task is free; the agent is told
    to do no more work, and anything it sends later is ignored. False if it had already ended."""
    name = getattr(user, "display_name", "") or user.get_username()
    stopped = AIPrecheck.objects.filter(pk=run.pk, status=AIPrecheck.Status.RUNNING).update(
        status=AIPrecheck.Status.FAILED, finished_at=timezone.now(), failure_reason=f"Stopped by {name}. Nothing was changed.")
    if not stopped:
        return False
    try:
        _call_agent(f"/precheck/runs/{run.run_id}/cancel", {})
    except AgentUnavailable:
        pass  # already stopped here; an answer that arrives later is ignored
    _announce(run)
    return True


def stop_question(q, user) -> bool:
    """A person stops waiting for an answer; one that arrives later is ignored."""
    name = getattr(user, "display_name", "") or user.get_username()
    stopped = type(q).objects.filter(pk=q.pk, status="pending").update(
        status="failed", answered_at=timezone.now(), failure_reason=f"Stopped by {name}.")
    if stopped:
        _announce_issue(q.issue)
    return bool(stopped)


def _announce(run: AIPrecheck) -> None:
    """The existing event mechanism: a live change notice, so every open job card refreshes."""
    _announce_issue(run.issue)


def _announce_issue(issue) -> None:
    notify("precheck", project=issue.project.key, key=issue.key)


MAX_QUESTIONS_SHOWN = 30


def question_dict(q) -> dict:
    return {"id": q.question_id, "question": q.question, "status": q.status, "answer": q.answer, "answer_status": q.answer_status,
            "sources": q.sources, "flags": q.flags, "failure_reason": q.failure_reason,
            "points": q.points, "outside_job": q.outside_job, "beyond_nz": q.beyond_nz,
            "asked_by": q.asked_by.display_name if q.asked_by else "", "created_at": q.created_at, "answered_at": q.answered_at}


def ask_question(issue, user, question: str):
    """A question about the task: saved, then answered by the agent in the background from the
    knowledge store. The last few questions and answers go with it, so a follow-up makes sense."""
    from .models import AssistantQuestion

    earlier = list(issue.assistant_questions.filter(status="answered").order_by("-created_at")[:4])[::-1]
    q = AssistantQuestion.objects.create(question_id=uuid.uuid4().hex, issue=issue, asked_by=user, question=question[:2000])
    try:
        _call_agent("/precheck/ask", {"job_id": str(issue.id), "question_id": q.question_id, "question": q.question,
                                      "history": [{"question": e.question, "answer": e.answer} for e in earlier]})
    except AgentUnavailable:
        q.status, q.failure_reason, q.answered_at = "failed", "The AI service is not reachable right now. Please ask again shortly.", timezone.now()
        q.save()
    _announce_issue(issue)
    return q


def _record_answer(event: dict) -> bool:
    from .models import AssistantQuestion

    q = AssistantQuestion.objects.select_for_update().select_related("issue__project").filter(question_id=event.get("run_id")).first()
    if q is None or q.status != "pending":
        return False
    if event.get("type") == "ai_assistant.answered":
        r = event.get("result") or {}
        q.status, q.answer, q.answer_status = "answered", str(r.get("answer", ""))[:5000], str(r.get("status", ""))[:12]
        q.sources, q.flags, q.cost_usd = r.get("sources") or [], r.get("flags") or [], float(r.get("cost_usd") or 0)
        q.points, q.outside_job, q.beyond_nz = r.get("points") or [], bool(r.get("outside_job")), bool(r.get("beyond_nz"))
    else:
        q.status, q.failure_reason = "failed", str(event.get("reason", ""))[:500] or "The AI could not answer."
    q.answered_at = timezone.now()
    q.save()
    _announce_issue(q.issue)
    return True


@transaction.atomic
def record_event(event: dict) -> bool:
    """An event from the agent. A finished run is never changed again: late or repeated events
    for it are ignored."""
    if str(event.get("type", "")).startswith("ai_assistant."):
        return _record_answer(event)
    if str(event.get("type", "")).startswith("ai_learning."):
        return _record_rule(event)
    if str(event.get("type", "")).startswith("ai_policy."):
        from .policies import record_revision

        return record_revision(event)
    if event.get("type") == "ai_precheck.gaps_updated":
        return _record_gaps(event)
    run = AIPrecheck.objects.select_for_update().select_related("issue__project").filter(run_id=event.get("run_id")).first()
    if run is None or run.status != AIPrecheck.Status.RUNNING:
        return False
    kind = event.get("type")
    if kind == "ai_precheck.progress":
        run.progress = (run.progress + [{k: event.get(k) for k in ("stage", "state", "label", "counts")}])[-MAX_PROGRESS_EVENTS:]
        run.save(update_fields=["progress"])
    elif kind == "ai_precheck.failed":
        run.status = AIPrecheck.Status.FAILED
        run.failure_reason = str(event.get("reason", ""))[:500] or "The pre-check stopped."
        run.finished_at = timezone.now()
        run.save()
    elif kind == "ai_precheck.directions_drafted":
        _store_draft(run, event)
    elif kind == "ai_precheck.completed":
        _store_result(run, event["result"])
        if run.kind == AIPrecheck.Kind.REVIEW:
            review_record.store_round(run, event["result"].get("review") or {})
        elif run.kind == AIPrecheck.Kind.GUIDE:
            run.guide = event["result"].get("guide") or {}
            run.save(update_fields=["guide"])
        elif run.kind in AIPrecheck.WP_KINDS:
            import base64
            import binascii

            run.gst = event["result"].get("gst") or {}
            try:
                run.workbook = base64.b64decode(event["result"].get("workbook_b64") or "", validate=True) or None
            except (binascii.Error, ValueError):
                run.workbook = None
            run.save(update_fields=["gst", "workbook"])
        from . import gaps, posting

        posting.post_result(run)
        if run.kind == AIPrecheck.Kind.PRECHECK:
            # The run's own result is posted above; its gaps are only kept, not posted again.
            gaps.store(run.issue, (event["result"].get("precheck") or {}).get("gaps") or {}, post=False)
    else:
        return False
    _announce(run)
    return True


def _record_gaps(event: dict) -> bool:
    """The agent re-checked a task's gaps on its own and something changed (or the case settled)."""
    from apps.issues.models import Issue

    from . import gaps

    job_id = str(event.get("job_id", ""))
    issue = Issue.objects.select_related("project").filter(pk=int(job_id) if job_id.isdigit() else 0).first()
    if issue is None:
        return False
    gaps.store(issue, event.get("report") or {})
    _announce_issue(issue)
    return True


def recheck_gaps(issue, *, finalize: bool = False) -> bool:
    """Ask the agent to re-check the task's gaps now (or to finalise the case). False if not reachable."""
    try:
        _call_agent("/precheck/gaps/finalize" if finalize else "/precheck/gaps/sweep", {"job_id": str(issue.id)})
        return True
    except AgentUnavailable:
        return False


def _store_draft(run: AIPrecheck, event: dict) -> None:
    """Direction Note items the AI drafted. They are added to the job, marked as AI-drafted with
    their reason; an item already on the job (same ref or same text) is left alone."""
    issue = run.issue
    existing = list(issue.direction_items.all())
    refs, texts = {i.ref for i in existing}, {i.text.lower() for i in existing}
    order = max([i.order for i in existing] + [-1]) + 1
    for item in event.get("items", []):
        text = " ".join(str(item.get("text", "")).split())[:500]
        ref = str(item.get("id", ""))[:10]
        if not text or not ref or ref in refs or text.lower() in texts:
            continue
        DirectionItem.objects.create(
            issue=issue, ref=ref, text=text, order=order, origin=DirectionItem.Origin.AI,
            reason=str(item.get("reason", ""))[:300], basis=str(item.get("basis", ""))[:20],
        )
        refs.add(ref)
        texts.add(text.lower())
        order += 1
    versions = event.get("versions") or {}
    for call in event.get("usage", []):
        if run.kind != AIPrecheck.Kind.DRAFT:
            break  # in a full run the completed event carries every call, including this one
        ModelRun.objects.create(
            precheck=run, node=call["node"], task_id=call.get("task_id", ""), model=call["model"], calls=call["calls"],
            input_tokens=call["input"], output_tokens=call["output"], cache_write_tokens=call["cache_write"],
            cache_read_tokens=call["cache_read"], prompt_version=versions.get("prompt", ""), skill_versions=versions.get("skills", {}),
        )
    if event.get("final"):
        run.status = AIPrecheck.Status.COMPLETE
        run.finished_at = timezone.now()
        run.save()


def _store_result(run: AIPrecheck, result: dict) -> None:
    run.status = AIPrecheck.Status.PARTIAL if result["status"] == "partial" else AIPrecheck.Status.COMPLETE
    run.verdict = result["verdict"]
    run.summary = result["summary"][:400]
    run.coverage_addressed = result["coverage"]["addressed"]
    run.coverage_total = result["coverage"]["total"]
    run.counts = result["counts"]
    run.direction_items = result["direction_items"]
    run.trail = result["trail"]
    run.skipped = result["skipped"]
    run.analysis = result.get("analysis") or {}
    run.precheck_type = result.get("precheck_type") or "auto"
    run.readiness = (result.get("readiness") or "")[:40]
    run.requests = result.get("requests") or []
    run.precheck = result.get("precheck") or {}
    usage = result["usage"]
    run.usage = {k: usage[k] for k in ("totals", "model_calls", "reader_calls", "cost_usd", "cache_share", "reused_answers", "budget")}
    run.models_used = result["models"]
    run.versions = result["versions"]
    run.knowledge_ids = result["knowledge_ids"]
    run.demo = bool(result.get("demo"))
    run.duration_s = result.get("duration_s")
    run.finished_at = timezone.now()
    run.save()

    evidence = {
        e["id"]: AIEvidence.objects.create(
            precheck=run, evidence_id=e["id"], file_id=e["file_id"], file_name=e["file_name"][:400],
            location=e["location"][:300], quote=e["quote"], drive_url=e["drive_url"][:1000],
        )
        for e in result["evidence"]
    }
    for order, f in enumerate(result["findings"]):
        finding = AIFinding.objects.create(
            precheck=run, finding_id=f["id"], order=order, direction_ref=f["direction_ref"], area=f["area"][:200],
            status=f["status"], severity=f["severity"], kind=f["kind"], title=f["title"][:300], why=f["why"][:500],
            source=f["source"], confidence=f["confidence"],
        )
        finding.evidence.set([evidence[e] for e in f["evidence_ids"] if e in evidence])
    for call in usage["calls"]:
        # Clipped to the columns: Postgres refuses an over-long value, and the whole result with it.
        ModelRun.objects.create(
            precheck=run, node=str(call["node"])[:20], task_id=str(call.get("task_id", ""))[:80], model=str(call["model"])[:80], calls=call["calls"],
            input_tokens=call["input"], output_tokens=call["output"], cache_write_tokens=call["cache_write"],
            cache_read_tokens=call["cache_read"], prompt_version=str(result["versions"]["prompt"])[:40],
            skill_versions=result["versions"]["skills"], knowledge_ids=result["knowledge_ids"],
        )


def current_disposition(finding) -> dict | None:
    rows = list(finding.feedback.all())
    if not rows or rows[-1].disposition == AIFeedback.Disposition.CLEARED:
        return None
    last = rows[-1]
    return {"disposition": last.disposition, "by": last.user.display_name if last.user else "", "at": last.created_at}


def serialize_run(run: AIPrecheck, full: bool = True) -> dict:
    head = {
        "run_id": run.run_id,
        "kind": run.kind,
        "status": run.status,
        "verdict": run.verdict,
        "summary": run.summary,
        "coverage": {"addressed": run.coverage_addressed, "total": run.coverage_total},
        "counts": run.counts,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
        "requested_by": run.requested_by.display_name if run.requested_by else "",
        "demo": run.demo,
    }
    if not full:
        return head
    findings = []
    for f in run.findings.all():
        findings.append({
            "id": f.id, "finding_id": f.finding_id, "direction_ref": f.direction_ref, "area": f.area, "status": f.status,
            "severity": f.severity, "kind": f.kind, "title": f.title, "why": f.why, "source": f.source, "confidence": f.confidence,
            "evidence": [
                {"id": e.evidence_id, "file_name": e.file_name, "location": e.location, "quote": e.quote, "drive_url": e.drive_url}
                for e in f.evidence.all()
            ],
            "disposition": current_disposition(f),
        })
    return {
        **head,
        "direction_items": run.direction_items,
        "trail": run.trail,
        "progress": run.progress,
        "skipped": run.skipped,
        "analysis": run.analysis,
        "precheck_type": run.precheck_type,
        "readiness": run.readiness,
        "requests": run.requests,
        "precheck": run.precheck,
        "failure_reason": run.failure_reason,
        "usage": run.usage,
        "models": run.models_used,
        "duration_s": run.duration_s,
        "findings": findings,
    }


LESSON_SCOPES = ("client", "project", "team", "firm")


def teach(issue, user, *, kind: str, item: str, note: str, scope: str = "client", source: str = "precheck", finding=None, run=None,
          precheck_type: str | None = None, entity_type: str = ""):
    """A correction becomes a lesson: active at once for this client; for the project, the team or
    the firm it waits for a lead or an admin (unless one is teaching it). The AI then drafts it as
    a rule in the background; until then the note itself applies."""
    from .models import PrecheckLesson

    scope = scope if scope in LESSON_SCOPES else "client"
    approver = can_approve_lessons(user, issue)
    wide = scope != "client"
    latest = run or issue.prechecks.filter(status__in=["complete", "partial"]).order_by("-created_at").first()
    lesson = PrecheckLesson.objects.create(
        client_scope=client_scope(issue), project_scope=f"project-{issue.project_id}", team_scope=team_scope(issue),
        scope=scope, status="active" if (not wide or approver) else "pending", kind=kind, item=item[:300], note=note[:1000],
        precheck_type=precheck_type if precheck_type is not None else ((latest.precheck_type if latest else "") or ""),
        entity_type=entity_type, issue=issue, run=latest, created_by=user, source=source,
        finding=finding, decided_by=user if wide and approver else None, decided_at=timezone.now() if wide and approver else None,
    )
    draft_rule(lesson)
    return lesson


def draft_rule(lesson) -> None:
    """Ask the agent to draft the lesson as a rule (when / do / why). Best-effort: if the agent is
    not reachable, the lesson's own note applies and the rule can be drafted later."""
    finding = lesson.finding
    body = {"lesson_id": lesson.id, "job_id": str(lesson.issue_id or ""), "kind": lesson.kind, "item": lesson.item, "note": lesson.note,
            "source": lesson.source, "scope": lesson.scope, "nature": lesson.precheck_type,
            "context": {"fs_line": finding.fs_line, "issue": finding.text, "why": finding.why} if finding else {}}
    try:
        _call_agent("/precheck/learn", body)
        lesson.drafting = "drafting"
    except AgentUnavailable:
        lesson.drafting = "failed"
    lesson.save(update_fields=["drafting"])


def _record_rule(event: dict) -> bool:
    from .models import PrecheckLesson

    lesson_id = str(event.get("run_id", "")).removeprefix("lesson-")
    lesson = PrecheckLesson.objects.select_for_update().filter(pk=int(lesson_id) if lesson_id.isdigit() else 0).first()
    if lesson is None or lesson.drafting != "drafting":
        return False
    rule = event.get("result") or {}
    if event.get("type") == "ai_learning.drafted" and rule.get("do"):
        lesson.rule_title, lesson.rule_when = str(rule.get("title", ""))[:200], str(rule.get("when", ""))[:600]
        lesson.rule_do, lesson.rule_why, lesson.drafting = str(rule["do"])[:800], str(rule.get("why", ""))[:600], "drafted"
    else:
        lesson.drafting = "failed"
    lesson.save()
    return True

