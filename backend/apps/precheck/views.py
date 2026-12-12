import hmac

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.issues.models import Issue
from apps.projects.keys import get_issue_or_404
from trackflow.naming import clean_name

from . import services
from . import review as review_record
from .models import CARD_PATH_ROLES, PRECHECK_TYPES, AgentNote, AIFeedback, Assumption, ReviewFinding, AIFinding, AIPrecheck, JobFolder, PrecheckLesson, folder_id_from

MAX_DIRECTION_ITEMS = 40


def _job(request, key: str) -> Issue:
    issue = get_issue_or_404(key, Issue.objects.select_related("project__client", "status", "drive_folder"))
    if not services.can_open_job(request.user, issue):
        raise PermissionDenied("You can't open this task, so you can't see or run its pre-check.")
    services.expire_stale(issue)  # a run that never reported back must not keep the task waiting
    return issue


def _runs(issue):
    return issue.prechecks.select_related("requested_by")


def _full(run):
    run = (
        AIPrecheck.objects.select_related("requested_by")
        .prefetch_related("findings__evidence", "findings__feedback__user")
        .get(pk=run.pk)
    )
    return services.serialize_run(run)


class JobPrecheckView(APIView):
    """GET /api/precheck/jobs/<key>/ — what the job card's pre-check panel shows: whether the
    job is set up, the latest run in full, and the list of earlier runs."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        runs = list(_runs(issue).filter(kind=AIPrecheck.Kind.PRECHECK)[:20])  # review rounds are on the Review tab
        draft = _runs(issue).filter(kind=AIPrecheck.Kind.DRAFT).first()
        return Response({
            "job": issue.key,
            "setup": services.setup_for(issue),
            "latest": _full(runs[0]) if runs else None,
            "history": [services.serialize_run(r, full=False) for r in runs],
            # The latest "draft the Direction Note" request, if any: running, done or failed.
            "draft": {"run_id": draft.run_id, "status": draft.status, "failure_reason": draft.failure_reason, "created_at": draft.created_at}
                     if draft else None,
        })


MAX_KEY_PATH = 1000  # a few paths or Drive links


class JobSetupView(APIView):
    """PUT /api/precheck/jobs/<key>/setup/ — link the job's Drive folder and set its Direction
    Note items."""

    permission_classes = [permissions.IsAuthenticated]

    def put(self, request, key):
        issue = _job(request, key)
        errors = {}
        if "drive_folder_url" in request.data:
            raw = str(request.data.get("drive_folder_url") or "").strip()
            if not raw:
                JobFolder.objects.filter(issue=issue).delete()
            else:
                folder_id = folder_id_from(raw)
                if not folder_id:
                    errors["drive_folder_url"] = ["Paste the link to the job's Google Drive folder."]
                else:
                    JobFolder.objects.update_or_create(
                        issue=issue, defaults={"folder_id": folder_id, "folder_url": raw[:500], "updated_by": request.user}
                    )
        if "precheck_type" in request.data:
            wanted = str(request.data.get("precheck_type") or "auto")
            if wanted not in {v for v, _ in PRECHECK_TYPES}:
                errors["precheck_type"] = ["Choose one of the pre-check types offered."]
            elif not JobFolder.objects.filter(issue=issue).update(precheck_type=wanted) and wanted != "auto":
                errors["precheck_type"] = ["Link the task's Drive folder first."]
        if "key_paths" in request.data:
            raw = request.data.get("key_paths")
            if not isinstance(raw, dict) or set(raw) - set(CARD_PATH_ROLES):
                errors["key_paths"] = ["Give the questionnaire, last year's financial statements, last year's workpapers, this year's draft statements or this year's general ledger."]
            else:
                paths = {role: " ".join(str(raw.get(role) or "").split())[:MAX_KEY_PATH] for role in CARD_PATH_ROLES}
                paths = {role: p for role, p in paths.items() if p}
                if not JobFolder.objects.filter(issue=issue).update(key_paths=paths) and paths:
                    errors["key_paths"] = ["Link the task's Drive folder first."]
        if "settings" in request.data:
            raw = request.data.get("settings")
            problem = _settings_problem(raw)
            if problem:
                errors["settings"] = [problem]
            else:
                clean = {k: " ".join(str(raw.get(k) or "").split())[:100] for k in services.SETTING_KEYS}
                clean = {k: v for k, v in clean.items() if v}
                if not JobFolder.objects.filter(issue=issue).update(accountant_settings=clean) and clean:
                    errors["settings"] = ["Link the task's Drive folder first."]
        if "direction_items" in request.data:
            items = request.data.get("direction_items")
            if not isinstance(items, list) or len(items) > MAX_DIRECTION_ITEMS:
                errors["direction_items"] = [f"Give a list of at most {MAX_DIRECTION_ITEMS} items."]
            else:
                texts = []
                for item in items:
                    text = " ".join(str(item.get("text", "") if isinstance(item, dict) else item).split())
                    if text and text not in texts:
                        texts.append(clean_name(text, max_length=500, what="A Direction Note item"))
                services.save_direction_items(issue, texts, request.user)
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        issue = _job(request, key)
        return Response(services.setup_for(issue))


def _settings_problem(raw) -> str:
    from datetime import date

    if not isinstance(raw, dict) or set(raw) - set(services.SETTING_KEYS):
        return "Give the entity type, the financial year, Xero completeness, IRD access and related records."
    dates = {}
    for k in ("year_start", "year_end"):
        if raw.get(k):
            try:
                dates[k] = date.fromisoformat(str(raw[k]))
            except ValueError:
                return "Give the financial year's dates as dates."
    if len(dates) == 2 and dates["year_start"] >= dates["year_end"]:
        return "The financial year must start before it ends."
    for k in ("xero_complete", "ird_access", "related_records"):
        if raw.get(k) not in (None, "", "yes", "no"):
            return "Answer yes, no or leave it unknown."
    if len(str(raw.get("location") or "")) > 100:
        return "Keep the location to 100 characters."
    if raw.get("entity_type") not in (None, "", *(v for v, _ in services.ENTITY_TYPES)):
        return "Choose the entity type: " + ", ".join(label for _, label in services.ENTITY_TYPES) + "."
    return ""


class RunListView(APIView):
    """POST /api/precheck/runs/ {job: key} — the "Run pre-check" button. Returns the new run
    at once; progress and the result arrive as events."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        issue = _job(request, str(request.data.get("job", "")))
        refused = _refuse_to_start(issue)
        if refused:
            return refused
        run = services.start_run(issue, request.user)
        return Response(_full(run), status=status.HTTP_201_CREATED)


def _refuse_to_start(issue):
    """The folder is never invented: without it nothing runs. A missing Direction Note is fine —
    the AI drafts one. One run at a time per job."""
    setup = services.setup_for(issue)
    if not setup["ready"]:
        return Response(
            {"detail": "This job needs a Google Drive folder before the pre-check can run.", "missing": setup["missing"]},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if _runs(issue).filter(status=AIPrecheck.Status.RUNNING).exists():
        return Response({"detail": "A pre-check is already running for this task."}, status=status.HTTP_409_CONFLICT)
    return None


class JobDraftView(APIView):
    """POST /api/precheck/jobs/<key>/draft/ — ask the AI to draft Direction Note items from the
    client's past jobs and the job folder, without running the pre-check. The items are added
    to the job, marked as AI-drafted, for a person to edit."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key):
        issue = _job(request, key)
        refused = _refuse_to_start(issue)
        if refused:
            return refused
        run = services.start_run(issue, request.user, kind=AIPrecheck.Kind.DRAFT)
        return Response({"run_id": run.run_id, "status": run.status, "failure_reason": run.failure_reason}, status=status.HTTP_201_CREATED)


class RunDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, run_id):
        run = get_object_or_404(AIPrecheck.objects.select_related("issue"), run_id=run_id)
        if not services.can_open_job(request.user, run.issue):
            raise PermissionDenied("You can't open this task, so you can't see its pre-check.")
        services.expire_stale(run.issue)
        return Response(_full(run))


class RunStopView(APIView):
    """POST /api/precheck/runs/<run_id>/stop/ — stop a pre-check, guide, review or Direction Note
    draft that is running. Anyone who can open the task may stop it."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, run_id):
        run = get_object_or_404(AIPrecheck.objects.select_related("issue__project"), run_id=run_id)
        if not services.can_open_job(request.user, run.issue):
            raise PermissionDenied("You can't open this task, so you can't stop its AI runs.")
        if not services.stop_run(run, request.user):
            return Response({"detail": "This run has already finished."}, status=status.HTTP_409_CONFLICT)
        return Response(_full(run))


class QuestionStopView(APIView):
    """POST /api/precheck/questions/<question_id>/stop/ — stop waiting for an answer."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, question_id):
        from .models import AssistantQuestion

        q = get_object_or_404(AssistantQuestion.objects.select_related("issue__project"), question_id=question_id)
        if not services.can_open_job(request.user, q.issue):
            raise PermissionDenied("You can't open this task, so you can't stop its questions.")
        if not services.stop_question(q, request.user):
            return Response({"detail": "This question has already been answered."}, status=status.HTTP_409_CONFLICT)
        q.refresh_from_db()
        return Response(services.question_dict(q))


class FindingDispositionView(APIView):
    """POST /api/precheck/findings/<id>/disposition/ {disposition} — a person's decision on a
    finding: accepted, rejected, not_applicable, needs_clarification, or cleared (undo)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        finding = get_object_or_404(AIFinding.objects.select_related("precheck__issue__project"), pk=pk)
        if not services.can_open_job(request.user, finding.precheck.issue):
            raise PermissionDenied("You can't open this task.")
        disposition = str(request.data.get("disposition", ""))
        if disposition not in AIFeedback.Disposition.values:
            return Response({"disposition": ["Choose accepted, rejected, not_applicable, needs_clarification or cleared."]}, status=400)
        AIFeedback.objects.create(finding=finding, user=request.user, disposition=disposition)
        services._announce(finding.precheck)
        return Response({"id": finding.id, "disposition": services.current_disposition(finding)})


# --- for the precheck-agent service only -------------------------------------------------------

class ServiceTokenPermission(permissions.BasePermission):
    message = "Invalid service token."

    def has_permission(self, request, view):
        token = request.headers.get("X-Precheck-Token", "")
        return bool(settings.PRECHECK_SERVICE_TOKEN) and hmac.compare_digest(token, settings.PRECHECK_SERVICE_TOKEN)


class InternalJobView(APIView):
    """GET /api/precheck/internal/jobs/<id>/ — the job card, Direction Note items and Drive
    folder, read by the agent's load_job node."""

    authentication_classes = []
    permission_classes = [ServiceTokenPermission]

    def get(self, request, issue_id):
        issue = get_object_or_404(Issue.objects.select_related("project__client", "status", "drive_folder"), pk=issue_id)
        return Response(services.job_payload(issue))


class InternalEventView(APIView):
    """POST /api/precheck/internal/events/ — progress, completed and failed events from the
    agent. There is no event that changes a job."""

    authentication_classes = []
    permission_classes = [ServiceTokenPermission]

    def post(self, request):
        accepted = services.record_event(request.data)
        return Response({"accepted": accepted}, status=status.HTTP_200_OK if accepted else status.HTTP_409_CONFLICT)


class JobLessonsView(APIView):
    """GET /api/precheck/jobs/<key>/lessons/ — the lessons this task's pre-check applies, and
    (for a lead or admin) firm-wide lessons waiting for approval.
    POST — teach the pre-check from a correction or something it missed: {kind, item, note, scope,
    precheck_type, entity_type}. It applies to this client at once; wider it waits for a lead or
    admin, unless one is making it. precheck_type is the type of check it is for ("" every type;
    left out: the type of this task's last run)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        can_approve = services.can_approve_lessons(request.user, issue)
        pending = (PrecheckLesson.objects.filter(scope__in=["project", "team", "firm"], status="pending").select_related("created_by", "issue")[:50]
                   if can_approve else [])
        return Response({
            "lessons": services.lessons_for(issue),
            "pending_firm_wide": [services.lesson_dict(lesson) for lesson in pending],
            "can_approve": can_approve,
        })

    def post(self, request, key):
        issue = _job(request, key)
        kind = str(request.data.get("kind") or "other")
        note = " ".join(str(request.data.get("note") or "").split())
        item = " ".join(str(request.data.get("item") or "").split())[:300]
        if kind not in PrecheckLesson.Kind.values:
            return Response({"kind": ["Choose not needed, wrong reason, missed item or other."]}, status=status.HTTP_400_BAD_REQUEST)
        if len(note) < 5:
            return Response({"note": ["Say in a few words what the pre-check should do differently."]}, status=status.HTTP_400_BAD_REQUEST)
        scope = str(request.data.get("scope") or ("firm" if request.data.get("firm_wide") else "client"))
        if scope not in services.LESSON_SCOPES:
            return Response({"scope": ["Choose this client, this project, the workspace or the firm."]}, status=status.HTTP_400_BAD_REQUEST)
        targets, problem = _rule_targets(request.data)
        if problem:
            return Response(problem, status=status.HTTP_400_BAD_REQUEST)
        lesson = services.teach(issue, request.user, kind=kind, item=item, note=note, scope=scope, source=str(request.data.get("source") or "precheck"),
                                **targets)
        return Response(services.lesson_dict(lesson), status=status.HTTP_201_CREATED)


def _rule_targets(data) -> tuple[dict, dict | None]:
    """The type of check and entity type a lesson is for, from a request; ({}, None) if not given."""
    out = {}
    if "precheck_type" in data:
        value = str(data.get("precheck_type") or "")
        if value not in {v for v, _ in PRECHECK_TYPES if v != "auto"} | {""}:
            return {}, {"precheck_type": ["Choose a type of check, or every type."]}
        out["precheck_type"] = value
    value = str(data.get("entity_type") or "")
    if value and value not in {v for v, _ in services.ENTITY_TYPES}:
        return {}, {"entity_type": ["Choose an entity type, or any."]}
    out["entity_type"] = value
    return out, None


class LessonLibraryView(APIView):
    """GET /api/precheck/lessons/?q=&type=&status= — the AI rules: every lesson that applies beyond
    one client (and, for a lead or admin, every client's own too).
    POST {kind, item, note, precheck_type, entity_type} — a rule for a type of check, not from any
    task: active at once from a lead or admin, else waiting for one (AFIT, 29 Oct 2026)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        from django.db.models import Q

        can_approve = services.can_add_rules(request.user)
        qs = PrecheckLesson.objects.select_related("created_by", "issue")
        if not can_approve:  # a client's own lessons are about that client: leads and admins only
            qs = qs.exclude(scope="client")
        if q := " ".join(str(request.query_params.get("q") or "").split()):
            qs = qs.filter(Q(note__icontains=q) | Q(item__icontains=q) | Q(rule_title__icontains=q) | Q(rule_do__icontains=q) | Q(rule_when__icontains=q))
        if (kind := request.query_params.get("type")) is not None and kind != "all":
            qs = qs.filter(precheck_type=kind)
        if (wanted := request.query_params.get("status")) in PrecheckLesson.Status.values:
            qs = qs.filter(status=wanted)
        return Response({
            "lessons": [services.lesson_dict(lesson) for lesson in qs[:300]],
            "can_approve": can_approve,
            "precheck_types": [{"value": v, "label": label} for v, label in PRECHECK_TYPES if v != "auto"],
            "entity_types": [{"value": v, "label": label} for v, label in services.ENTITY_TYPES],
        })

    def post(self, request):
        kind = str(request.data.get("kind") or "missed")
        note = " ".join(str(request.data.get("note") or "").split())
        item = " ".join(str(request.data.get("item") or "").split())[:300]
        if kind not in PrecheckLesson.Kind.values:
            return Response({"kind": ["Choose not needed, wrong reason, missed item or other."]}, status=status.HTTP_400_BAD_REQUEST)
        if len(note) < 5:
            return Response({"note": ["Say in a few words what the AI should check or do."]}, status=status.HTTP_400_BAD_REQUEST)
        targets, problem = _rule_targets({"precheck_type": "", **request.data})
        if problem:
            return Response(problem, status=status.HTTP_400_BAD_REQUEST)
        lesson = services.add_rule(request.user, kind=kind, item=item, note=note, **targets)
        return Response(services.lesson_dict(lesson), status=status.HTTP_201_CREATED)


class LessonDetailView(APIView):
    """PATCH /api/precheck/lessons/<id>/ {status: active|disabled} — approve a firm-wide lesson (a
    lead or admin), or switch a lesson off (its author, or a lead or admin)."""

    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        lesson = get_object_or_404(PrecheckLesson.objects.select_related("issue__project", "created_by"), pk=pk)
        if lesson.issue is None:  # a rule from the AI rules page
            if not (services.can_add_rules(request.user) or lesson.created_by_id == request.user.id):
                raise PermissionDenied("You can't change this rule.")
            approver = services.can_add_rules(request.user)
        elif not services.can_open_job(request.user, lesson.issue):
            raise PermissionDenied("You can't change this lesson.")
        else:
            approver = services.can_approve_lessons(request.user, lesson.issue) or services.can_add_rules(request.user)
        wanted = request.data.get("status")
        if wanted == "active":
            if not approver:
                raise PermissionDenied("Only a lead or an admin can approve a lesson for all clients.")
        elif wanted == "disabled":
            if not (approver or lesson.created_by_id == request.user.id):
                raise PermissionDenied("Only the person who taught it, a lead or an admin can switch a lesson off.")
        else:
            return Response({"status": ["Use active or disabled."]}, status=status.HTTP_400_BAD_REQUEST)
        lesson.status, lesson.decided_by, lesson.decided_at = wanted, request.user, timezone.now()
        lesson.save(update_fields=["status", "decided_by", "decided_at"])
        return Response(services.lesson_dict(lesson))


# --- the review of the draft financial statements -------------------------------------------------

def _text(request, name: str, limit: int) -> str:
    return " ".join(str(request.data.get(name) or "").split())[:limit]


class JobReviewView(APIView):
    """GET /api/precheck/jobs/<key>/review/ — the Review tab: assumptions, findings with their
    responses, the latest round in full and the earlier rounds."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        return Response(review_record.state(issue, request.user))


class ReviewRunView(APIView):
    """POST /api/precheck/jobs/<key>/review/runs/ — "Run AI review": one round. Returns at once;
    progress and the result arrive as events."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key):
        issue = _job(request, key)
        if review_record.session_for(issue).status == "complete":
            return Response({"detail": "This review is complete. Reopen it to run another round."}, status=status.HTTP_409_CONFLICT)
        refused = _refuse_to_start(issue)
        if refused:
            return refused
        run = services.start_run(issue, request.user, kind=AIPrecheck.Kind.REVIEW)
        return Response({**services.serialize_run(run), "review": run.review}, status=status.HTTP_201_CREATED)


class AssumptionListView(APIView):
    """POST /api/precheck/jobs/<key>/assumptions/ — record an assumption or judgement:
    {area, fs_line, amount, judgement, basis, evidence}."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key):
        issue = _job(request, key)
        data, errors = _assumption_fields(request)
        if not data.get("judgement"):
            errors["judgement"] = ["Say what was assumed or decided."]
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        a = review_record.save_assumption(issue, request.user, data)
        return Response(review_record.assumption_dict(a), status=status.HTTP_201_CREATED)


class AssumptionDetailView(APIView):
    """PATCH /api/precheck/assumptions/<id>/ — edit it (the earlier wording is kept) or
    withdraw it: {status: "withdrawn"}."""

    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk):
        a = get_object_or_404(Assumption.objects.select_related("issue__project", "updated_by"), pk=pk)
        if not services.can_open_job(request.user, a.issue):
            raise PermissionDenied("You can't open this task.")
        data, errors = _assumption_fields(request)
        if "status" in request.data:
            if request.data["status"] not in ("active", "withdrawn"):
                errors["status"] = ["Use active or withdrawn."]
            else:
                data["status"] = request.data["status"]
        if "judgement" in data and not data["judgement"]:
            errors["judgement"] = ["Say what was assumed or decided."]
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        a = review_record.save_assumption(a.issue, request.user, data, a)
        return Response(review_record.assumption_dict(a))


def _assumption_fields(request) -> tuple[dict, dict]:
    from decimal import Decimal, InvalidOperation

    data, errors = {}, {}
    if "area" in request.data:
        if request.data["area"] not in Assumption.Area.values:
            errors["area"] = ["Choose one of the areas offered."]
        else:
            data["area"] = request.data["area"]
    for name, limit in (("fs_line", 200), ("evidence", 500)):
        if name in request.data:
            data[name] = _text(request, name, limit)
    for name in ("judgement", "basis"):
        if name in request.data:
            data[name] = str(request.data.get(name) or "").strip()[:2000]
    if "amount" in request.data:
        raw = str(request.data.get("amount") or "").replace(",", "").replace("$", "").strip()
        try:
            data["amount"] = Decimal(raw) if raw else None
        except InvalidOperation:
            errors["amount"] = ["Give an amount, e.g. 1,250.00, or leave it empty."]
    return data, errors


class ReviewFindingRespondView(APIView):
    """POST /api/precheck/review-findings/<id>/respond/ {response, note} — agree, fixed, not an
    issue (closes it; a note is required) or wrong reason (a note is required)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        finding = get_object_or_404(ReviewFinding.objects.select_related("issue__project"), pk=pk)
        if not services.can_open_job(request.user, finding.issue):
            raise PermissionDenied("You can't open this task.")
        response = str(request.data.get("response") or "")
        note = str(request.data.get("note") or "").strip()
        if response not in ReviewFinding.Response.values:
            return Response({"response": ["Choose agree, fixed, not an issue or wrong reason."]}, status=status.HTTP_400_BAD_REQUEST)
        if response in review_record.NOTE_REQUIRED and len(note) < 5:
            return Response({"note": ["Say why, so the AI learns from it."]}, status=status.HTTP_400_BAD_REQUEST)
        finding = review_record.respond(finding, response, note, request.user)
        # Closing a finding, or correcting its reason, teaches the AI (this client at once; wider
        # once a lead approves).
        if response in review_record.NOTE_REQUIRED:
            services.teach(finding.issue, request.user, kind="not_needed" if response == "not_an_issue" else "wrong_reason",
                           item=finding.text[:300], note=note, scope=str(request.data.get("scope") or "client"), source="review",
                           finding=finding, run=finding.last_run)
        services._announce_issue(finding.issue)
        return Response(review_record.finding_dict(finding))


class ReviewMissedView(APIView):
    """POST /api/precheck/jobs/<key>/review/missed/ {area, fs_line, issue, note} — something the
    AI missed: an open finding raised by a person, reviewed with the rest next round."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key):
        issue = _job(request, key)
        text = _text(request, "issue", 1000)
        if len(text) < 5:
            return Response({"issue": ["Say what was missed."]}, status=status.HTTP_400_BAD_REQUEST)
        f = review_record.add_missed(issue, request.user, _text(request, "area", 100), _text(request, "fs_line", 200), text, _text(request, "note", 1000))
        services.teach(issue, request.user, kind="missed", item=text[:300], note=_text(request, "note", 1000) or text,
                       scope=str(request.data.get("scope") or "client"), source="review", finding=f)
        services._announce_issue(issue)
        return Response(review_record.finding_dict(f), status=status.HTTP_201_CREATED)


class ReviewCompleteView(APIView):
    """POST /api/precheck/jobs/<key>/review/complete/ {note} — the reviewer completes the review.
    With high findings still open, a note saying why is required. {reopen: true} reopens it."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key):
        issue = _job(request, key)
        if not (issue.reviewer_id == request.user.id or services.can_approve_lessons(request.user, issue)):
            raise PermissionDenied("Only the task's reviewer, a lead or an admin can complete or reopen the review.")
        session = review_record.session_for(issue)
        note = str(request.data.get("note") or "").strip()[:1000]
        if request.data.get("reopen"):
            session.status, session.completed_by, session.completed_at = "in_progress", None, None
        else:
            high = review_record.open_high(issue)
            if high and len(note) < 5:
                return Response({"note": [f"{high} high finding{'s are' if high != 1 else ' is'} still open. Say why the review can be completed anyway."]},
                                status=status.HTTP_400_BAD_REQUEST)
            session.status, session.completed_by, session.completed_at, session.completion_note = "complete", request.user, timezone.now(), note
        session.save()
        services._announce_issue(issue)
        return Response(review_record.state(issue, request.user)["session"])


class JobAskView(APIView):
    """GET /api/precheck/jobs/<key>/ask/ — the conversation about this task (latest questions).
    POST {question} — ask the AI. Answered in the background from this task's knowledge."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        rows = list(issue.assistant_questions.select_related("asked_by").order_by("-created_at")[: services.MAX_QUESTIONS_SHOWN])[::-1]
        return Response({"questions": [services.question_dict(q) for q in rows]})

    def post(self, request, key):
        issue = _job(request, key)
        question = " ".join(str(request.data.get("question") or "").split())
        if len(question) < 3:
            return Response({"question": ["Type a question."]}, status=status.HTTP_400_BAD_REQUEST)
        if issue.assistant_questions.filter(status="pending").count() >= 3:
            return Response({"detail": "Wait for the answers to your earlier questions."}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        if not services.setup_for(issue)["ready"]:
            return Response({"detail": "Link the task's Google Drive folder first."}, status=status.HTTP_400_BAD_REQUEST)
        q = services.ask_question(issue, request.user, question)
        return Response(services.question_dict(q), status=status.HTTP_201_CREATED)


class AccountantAnswersView(APIView):
    """GET /api/precheck/jobs/<key>/answers/ — the accountant's answers to pre-check questions.
    POST {question, answer} — answer one; every later run is given it and does not ask again."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        return Response({"answers": [services.answer_dict(a) for a in issue.accountant_answers.select_related("answered_by")]})

    def post(self, request, key):
        from .models import AccountantAnswer

        issue = _job(request, key)
        question = " ".join(str(request.data.get("question") or "").split())[:1000]
        answer = str(request.data.get("answer") or "").strip()[:2000]
        if len(question) < 3 or len(answer) < 2:
            return Response({"answer": ["Give the question and your answer."]}, status=status.HTTP_400_BAD_REQUEST)
        latest = issue.prechecks.filter(kind=AIPrecheck.Kind.PRECHECK).order_by("-created_at").first()
        a = AccountantAnswer.objects.create(issue=issue, question=question, answer=answer, run=latest, answered_by=request.user)
        services._announce_issue(issue)
        return Response(services.answer_dict(a), status=status.HTTP_201_CREATED)


class JobGuideView(APIView):
    """GET /api/precheck/jobs/<key>/guide/ — the latest preparation guide in full, and earlier ones.
    POST — write a new guide (after a pre-check). Returns at once; the result arrives as events."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        runs = list(_runs(issue).filter(kind=AIPrecheck.Kind.GUIDE)[:20])
        latest = runs[0] if runs else None
        return Response({
            "latest": ({**services.serialize_run(latest), "guide": latest.guide} if latest else None),
            "history": [services.serialize_run(r, full=False) for r in runs],
            "has_precheck": issue.prechecks.filter(kind=AIPrecheck.Kind.PRECHECK, status__in=["complete", "partial"]).exists(),
        })

    def post(self, request, key):
        issue = _job(request, key)
        refused = _refuse_to_start(issue)
        if refused:
            return refused
        run = services.start_run(issue, request.user, kind=AIPrecheck.Kind.GUIDE)
        return Response({**services.serialize_run(run), "guide": run.guide}, status=status.HTTP_201_CREATED)


# --- the WP Agent: GST reconciliation (AFIT, 8 Nov 2026) ----------------------------------------------------

WP_BASES = ("payments", "invoice", "hybrid")
WP_FREQUENCIES = ("monthly", "two_monthly", "six_monthly")
WP_SETUP_TEXT = ("entity", "ird_number", "fy_start", "balance_date", "software", "currency", "gl_version", "gst_accounts", "tolerance")
# The WP Agent's reconciliation agents (10 Nov 2026) and the settings each one adds to the common ones.
WP_AGENTS = {
    "gst": {"name": "GST reconciliation", "extra": ()},
    "wages": {"name": "Wages (PAYE) reconciliation",
              "extra": ("wage_expense_accounts", "payroll_liability_accounts", "schedular_payments", "opening_ird_payable", "other_expense_adjustments")},
    "ica": {"name": "Imputation (ICA) reconciliation",
            "extra": ("opening_ica", "terminal_tax", "prov3_tax", "retained_earnings", "permanent_differences", "timing_differences", "ic33", "ic30",
                      "other_adjustments")},
}


WP_AGENTS["ewp"] = {"name": "Electronic workpapers", "extra": ("entity_type", "gst_status", "reviewed_by")}
EWP_WORKPAPERS = ("B1", "F1.1", "M1", "Q1", "Q3a", "S2", "T2", "V1", "V2", "V5", "D1")


def _agent(request) -> str:
    raw = request.query_params.get("agent") or (request.data.get("agent") if isinstance(request.data, dict) else None) or "gst"
    return raw if raw in WP_AGENTS else "gst"


def wp_dict(run: AIPrecheck) -> dict:
    return {**services.serialize_run(run, full=False), "gst": run.gst, "progress": run.progress, "failure_reason": run.failure_reason,
            "options": run.options, "has_workpaper": bool(run.workbook)}


def _wp_defaults(issue, latest, agent: str = "gst") -> dict:
    """What the form starts with: the last run's inputs, else what the task already knows."""
    if latest is not None and latest.options:
        return latest.options
    setup = services.setup_for(issue)
    project = issue.project
    return {"drive_link": setup["drive_folder_url"], "ar_link": "", "ap_link": "", "choices": {},
            "setup": {"entity": project.client.name if project.client_id else project.name, "fy_start": setup["settings"].get("year_start", ""),
                      "balance_date": setup["settings"].get("year_end", ""), "basis": "payments", "frequency": "two_monthly", "software": "Xero",
                      "currency": "NZD", "ird_number": "", "gl_version": "", "gst_accounts": "", "first_year": False, "tolerance": "0",
                      **{k: "" for k in WP_AGENTS[agent]["extra"]}}}


class JobWpAgentView(APIView):
    """GET /api/precheck/jobs/<key>/wp-agent/?agent=gst|wages|ica — that reconciliation's latest run,
    earlier ones, and the form's starting values. POST {agent, drive_link, ar_link?, ap_link?, setup: {...},
    choices: {ar_gl_fallback?, ap_gl_fallback?}} — run it (agent defaults to gst). Returns at once;
    progress and the result arrive as events. The agent reads Drive read-only; nothing is posted or filed."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        agent = _agent(request)
        runs = list(_runs(issue).filter(kind=agent)[:20])
        latest = runs[0] if runs else None
        if latest is not None and agent == AIPrecheck.Kind.EWP:
            services.ensure_ewp_views(latest)  # a run from before the web views gets them (12 Dec 2026)
        return Response({"agent": agent, "agents": [{"key": k, "name": v["name"], "settings": list(v["extra"])} for k, v in WP_AGENTS.items()],
                         "latest": wp_dict(latest) if latest else None, "history": [services.serialize_run(r, full=False) for r in runs],
                         "defaults": _wp_defaults(issue, latest, agent)})

    def post(self, request, key):
        issue = _job(request, key)
        data = request.data if isinstance(request.data, dict) else {}
        agent = _agent(request)
        link = str(data.get("drive_link") or "").strip()
        raw = data.get("setup") if isinstance(data.get("setup"), dict) else {}
        errors = {}
        if not link:
            errors["drive_link"] = ["Paste the Google Drive link of the folder (or files) holding the documents."]
        if not str(raw.get("balance_date") or "").strip():
            errors["balance_date"] = ["Give the balance date (the financial year end)."]
        basis, freq = str(raw.get("basis") or "payments"), str(raw.get("frequency") or "two_monthly")
        if basis not in WP_BASES:
            errors["basis"] = ["Choose payments, invoice or hybrid."]
        if freq not in WP_FREQUENCIES:
            errors["frequency"] = ["Choose monthly, two-monthly or six-monthly."]
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        if _runs(issue).filter(kind=agent, status=AIPrecheck.Status.RUNNING).exists():
            return Response({"detail": f"A {WP_AGENTS[agent]['name']} is already running for this task."}, status=status.HTTP_409_CONFLICT)
        choices = data.get("choices") if isinstance(data.get("choices"), dict) else {}
        options = {
            "drive_link": link[:4000], "ar_link": str(data.get("ar_link") or "").strip()[:2000], "ap_link": str(data.get("ap_link") or "").strip()[:2000],
            "setup": {**{k: str(raw.get(k) or "").strip()[:300] for k in WP_SETUP_TEXT + WP_AGENTS[agent]["extra"]}, "basis": basis, "frequency": freq,
                      "first_year": bool(raw.get("first_year"))},
            "choices": {"ar_gl_fallback": bool(choices.get("ar_gl_fallback")), "ap_gl_fallback": bool(choices.get("ap_gl_fallback"))},
            "prepared_by": request.user.display_name or request.user.username,
            "firm": getattr(settings, "WP_AGENT_FIRM_NAME", "BDS Chartered Accountants Ltd"),
        }
        if agent == "ewp":
            chosen = data.get("workpapers") if isinstance(data.get("workpapers"), list) else list(EWP_WORKPAPERS)
            options["workpapers"] = [w for w in EWP_WORKPAPERS if w in chosen]
            if not options["workpapers"]:
                return Response({"workpapers": ["Choose at least one workpaper."]}, status=status.HTTP_400_BAD_REQUEST)
            if not options["setup"].get("entity"):
                return Response({"entity": ["Give the entity's name: documents are matched to it."]}, status=status.HTTP_400_BAD_REQUEST)
        run = services.start_run(issue, request.user, kind=agent, options=options)
        return Response(wp_dict(run), status=status.HTTP_201_CREATED)


class WorkpaperView(APIView):
    """GET /api/precheck/runs/<run_id>/workpaper.xlsx — the WP Agent's Excel workpaper."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, run_id):
        from django.http import HttpResponse

        run = get_object_or_404(AIPrecheck.objects.select_related("issue__project"), run_id=run_id, kind__in=AIPrecheck.WP_KINDS)
        if not services.can_open_job(request.user, run.issue):
            raise PermissionDenied("You can't open this task.")
        if not run.workbook:
            return Response({"detail": "This run has no workpaper."}, status=status.HTTP_404_NOT_FOUND)
        setup = (run.options or {}).get("setup") or {}
        import re

        label = WP_AGENTS.get(run.kind, WP_AGENTS["gst"])["name"]
        title = f"{label} {setup.get('entity') or run.issue.key} {setup.get('balance_date') or ''}"
        name = " ".join(re.sub(r"[^\w .()-]+", "", title).split())[:120] or label
        macro = run.kind == AIPrecheck.Kind.EWP  # the firm's macro-enabled template
        content_type = "application/vnd.ms-excel.sheet.macroEnabled.12" if macro else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        response = HttpResponse(bytes(run.workbook), content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{name}.{"xlsm" if macro else "xlsx"}"'
        return response


def _workpaper_name(run) -> tuple[str, str]:
    """(file name, content type) of a run's workpaper."""
    import re

    setup = (run.options or {}).get("setup") or {}
    label = WP_AGENTS.get(run.kind, WP_AGENTS["gst"])["name"]
    title = f"{label} {setup.get('entity') or run.issue.key} {setup.get('balance_date') or ''}"
    name = " ".join(re.sub(r"[^\w .()-]+", "", title).split())[:120] or label
    macro = run.kind == AIPrecheck.Kind.EWP
    content_type = "application/vnd.ms-excel.sheet.macroEnabled.12" if macro else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return f"{name}.{'xlsm' if macro else 'xlsx'}", content_type


class WorkpaperDriveView(APIView):
    """POST /api/precheck/runs/<run_id>/workpaper/drive/ — save the run's workpaper into the task's Google Drive
    folder (AFIT, 21 Nov 2026) and keep its link on the run. Saving again replaces the file (same link)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, run_id):
        import base64

        run = get_object_or_404(AIPrecheck.objects.select_related("issue__project", "issue__drive_folder"), run_id=run_id, kind__in=AIPrecheck.WP_KINDS)
        if not services.can_open_job(request.user, run.issue):
            raise PermissionDenied("You can't open this task.")
        if not run.workbook:
            return Response({"detail": "This run has no workpaper."}, status=status.HTTP_404_NOT_FOUND)
        folder = getattr(run.issue, "drive_folder", None)
        if folder is None or not folder.folder_id:
            return Response({"detail": "Link the task's Google Drive folder first."}, status=status.HTTP_400_BAD_REQUEST)
        name, content_type = _workpaper_name(run)
        try:
            saved = services._call_agent("/precheck/drive/upload", {"folder_id": folder.folder_id, "name": name, "mime_type": content_type,
                                                                     "workbook_b64": base64.b64encode(bytes(run.workbook)).decode()}, timeout=120)
        except services.AgentRefused as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except services.AgentUnavailable:
            return Response({"detail": "The WP Agent is not reachable just now. Try again shortly."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        run.gst = {**(run.gst or {}), "drive_file": {"name": saved.get("name", name), "url": saved.get("web_url", ""), "id": saved.get("id", ""),
                                                     "saved_at": timezone.now().isoformat(), "saved_by": request.user.display_name}}
        run.save(update_fields=["gst"])
        return Response(wp_dict(run))


class WorkpaperEditView(APIView):
    """PATCH /api/precheck/runs/<run_id>/workpaper/ {cells: [{id, value}]} — correct the electronic
    workpapers' cells the agent filled; the workbook is rewritten (input cells only) and every change
    is logged. Returns the run as the WP Agent panel shows it."""

    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, run_id):
        run = get_object_or_404(AIPrecheck.objects.select_related("issue__project"), run_id=run_id, kind=AIPrecheck.Kind.EWP)
        if not services.can_open_job(request.user, run.issue):
            raise PermissionDenied("You can't open this task.")
        if run.status not in (AIPrecheck.Status.COMPLETE, AIPrecheck.Status.PARTIAL) or not run.workbook:
            return Response({"detail": "Only a finished run's workbook can be edited."}, status=status.HTTP_409_CONFLICT)
        cells = request.data.get("cells") if isinstance(request.data, dict) else None
        if not isinstance(cells, list) or not cells or len(cells) > 500:
            return Response({"cells": ["Send the cells to change."]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            out = services.apply_workpaper_edits(run, [c for c in cells if isinstance(c, dict)], request.user)
        except services.AgentRefused as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except services.AgentUnavailable:
            return Response({"detail": "The WP Agent is not reachable just now, so the workbook wasn't changed. Try again shortly."},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if out.get("errors") and not out.get("changed"):
            return Response({"cells": out["errors"]}, status=status.HTTP_400_BAD_REQUEST)
        run.refresh_from_db()
        return Response({**wp_dict(run), "errors": out.get("errors") or {}})


class WorkpaperReviewView(APIView):
    """PATCH /api/precheck/runs/<run_id>/workpaper/review/ {id, cleared, note?} — a reviewer clears or reopens one of
    the agent's review points on the electronic workpapers (12 Dec 2026). Returns the run."""

    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, run_id):
        run = get_object_or_404(AIPrecheck.objects.select_related("issue__project"), run_id=run_id, kind=AIPrecheck.Kind.EWP)
        if not services.can_open_job(request.user, run.issue):
            raise PermissionDenied("You can't open this task.")
        data = request.data if isinstance(request.data, dict) else {}
        point = str(data.get("id") or "")
        if not point or not isinstance(data.get("cleared"), bool):
            return Response({"detail": "Send the review point's id and whether it's cleared."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            services.set_review_point(run, point, data["cleared"], request.user, str(data.get("note") or ""))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        run.refresh_from_db()
        return Response(wp_dict(run))


class MilestonesView(APIView):
    """GET /api/precheck/jobs/<key>/milestones/ — when each stage of the task happened.
    POST {kind: checks|preparation|adjustments, on?: date, note?} — stamp a stage (today by default)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        from .posting import milestone_dict

        issue = _job(request, key)
        return Response({"milestones": [milestone_dict(m) for m in issue.milestones.select_related("by")]})

    def post(self, request, key):
        from datetime import date

        from .models import TaskMilestone
        from .posting import milestone_dict

        issue = _job(request, key)
        kind = str(request.data.get("kind") or "")
        if kind not in TaskMilestone.PERSON_KINDS:
            return Response({"kind": ["Choose checks, preparation or adjustments."]}, status=status.HTTP_400_BAD_REQUEST)
        try:
            on = date.fromisoformat(str(request.data.get("on"))) if request.data.get("on") else timezone.localdate()
        except ValueError:
            return Response({"on": ["Give a date."]}, status=status.HTTP_400_BAD_REQUEST)
        if on > timezone.localdate():
            return Response({"on": ["The date cannot be in the future."]}, status=status.HTTP_400_BAD_REQUEST)
        m = TaskMilestone.objects.create(issue=issue, kind=kind, on=on, note=" ".join(str(request.data.get("note") or "").split())[:300],
                                         by=request.user)
        services._announce_issue(issue)
        return Response(milestone_dict(m), status=status.HTTP_201_CREATED)



class JobStagesView(APIView):
    """GET /api/precheck/jobs/<key>/stages/ — the task's five stages for the milestone bar: each one
    done, active or still to come, with its date and how many comments it has (AFIT, 12 Nov 2026)."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        from . import stages

        issue = _job(request, key)
        return Response({"stages": stages.stage_states(issue)})


class JobStageNoteView(APIView):
    """POST /api/precheck/jobs/<key>/stage-note/ {stage} — the AI's draft of a comment recording that
    stage's completion, from its latest results. Nothing is posted: the person edits it and posts it
    as a comment on the stage."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, key):
        from . import stages

        issue = _job(request, key)
        stage = str(request.data.get("stage") or "")
        if stage not in stages.LABELS:
            return Response({"stage": [f"Choose one of: {', '.join(stages.LABELS)}."]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(stages.draft_note(issue, stage, request.user))


class JobGapsView(APIView):
    """GET /api/precheck/jobs/<key>/gaps/ — what the pre-check has not found yet and what it found by
    searching every document: each item's status (provisional until the case settles).
    POST {action: "recheck" | "finalize"} — check again now, or finalise the case now (every item still
    not found is then confirmed missing). Both run in the background; the result arrives as an event."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        from . import gaps

        issue = _job(request, key)
        folder = getattr(issue, "drive_folder", None)
        report = folder.gap_report if folder else {}
        return Response({**gaps.summary(report), "updated_at": folder.gap_report_at if folder else None})

    def post(self, request, key):
        issue = _job(request, key)
        action = str(request.data.get("action") or "")
        if action not in ("recheck", "finalize"):
            return Response({"action": ["recheck or finalize"]}, status=status.HTTP_400_BAD_REQUEST)
        if not services.recheck_gaps(issue, finalize=action == "finalize"):
            return Response({"detail": "The AI service is not reachable right now. Please try again shortly."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"status": "checking"}, status=status.HTTP_202_ACCEPTED)


AGENT_KEYS = {k for k, _ in AgentNote.AGENTS}


def _note_agents(raw):
    """The agents a note is for: a list naming some of them; none (or all) means every agent."""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list) or set(raw) - AGENT_KEYS:
        return None
    return [] if set(raw) == AGENT_KEYS else [k for k in ("precheck", "guide", "review", "ask") if k in raw]


class JobAgentNotesView(APIView):
    """GET /api/precheck/jobs/<key>/notes/ — the task's special notes to the AI agents.
    POST {text, agents} — add one (AFIT, 13 Nov 2026). Every later run of the agents it names
    follows it; anyone who works on the task may add one."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, key):
        issue = _job(request, key)
        lead = services.can_approve_lessons(request.user, issue)
        notes = [{**n, "can_edit": lead or n["by_id"] == request.user.id} for n in services.agent_notes(issue)]
        return Response({"notes": notes, "max": services.MAX_AGENT_NOTES})

    def post(self, request, key):
        issue = _job(request, key)
        text = str(request.data.get("text") or "").strip()[:1000]
        agents = _note_agents(request.data.get("agents"))
        if len(text) < 3:
            return Response({"text": ["Write the note for the AI."]}, status=status.HTTP_400_BAD_REQUEST)
        if agents is None:
            return Response({"agents": ["Choose from the pre-check, the preparation guide, the review and Ask."]}, status=status.HTTP_400_BAD_REQUEST)
        if issue.agent_notes.count() >= services.MAX_AGENT_NOTES:
            return Response({"text": [f"A task can have at most {services.MAX_AGENT_NOTES} notes. Remove one first."]}, status=status.HTTP_400_BAD_REQUEST)
        note = AgentNote.objects.create(issue=issue, text=text, agents=agents, created_by=request.user)
        services._announce_issue(issue)
        return Response({**services.agent_note_dict(note), "can_edit": True}, status=status.HTTP_201_CREATED)


class JobAgentNoteDetailView(APIView):
    """PATCH / DELETE /api/precheck/jobs/<key>/notes/<id>/ — change or remove a note: its author,
    or a lead or admin."""

    permission_classes = [permissions.IsAuthenticated]

    def _note(self, request, key, pk):
        issue = _job(request, key)
        note = get_object_or_404(issue.agent_notes, pk=pk)
        if note.created_by_id != request.user.id and not services.can_approve_lessons(request.user, issue):
            raise PermissionDenied("Only the person who wrote this note, or a lead, can change it.")
        return issue, note

    def patch(self, request, key, pk):
        issue, note = self._note(request, key, pk)
        if "text" in request.data:
            text = str(request.data.get("text") or "").strip()[:1000]
            if len(text) < 3:
                return Response({"text": ["Write the note for the AI."]}, status=status.HTTP_400_BAD_REQUEST)
            note.text = text
        if "agents" in request.data:
            agents = _note_agents(request.data.get("agents"))
            if agents is None:
                return Response({"agents": ["Choose from the pre-check, the preparation guide, the review and Ask."]}, status=status.HTTP_400_BAD_REQUEST)
            note.agents = agents
        note.save()
        services._announce_issue(issue)
        return Response({**services.agent_note_dict(note), "can_edit": True})

    def delete(self, request, key, pk):
        issue, note = self._note(request, key, pk)
        note.delete()
        services._announce_issue(issue)
        return Response(status=status.HTTP_204_NO_CONTENT)
