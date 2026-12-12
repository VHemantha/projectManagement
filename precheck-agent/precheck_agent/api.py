"""HTTP API of the precheck-agent service. Called only by the PM application, which has already
checked that the user may open the job; every request must carry the shared service token."""
import hmac
import threading
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from . import __version__, runner
from .config import get_settings
from .llm import model_id
from .store import get_store

@asynccontextmanager
async def lifespan(_app):
    # Runs the previous process left unfinished are reported as failed, in the background so
    # start-up is not held up while AFIT Connect is itself restarting.
    threading.Thread(target=runner.fail_orphans, name="fail-orphans", daemon=True).start()
    # Tasks with missing-information gaps still open are re-checked on their own (gaps.py).
    runner.start_sweeper()
    yield
    runner._sweeper_stop.set()


app = FastAPI(title="AFIT Connect pre-check agent", version=__version__, lifespan=lifespan)


def require_token(x_precheck_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_precheck_token, get_settings().service_token):
        raise HTTPException(status_code=401, detail="Invalid service token.")


class RunRequest(BaseModel):
    job_id: str
    run_id: str | None = None
    mode: Literal["precheck", "draft", "review", "guide", "gst", "wages", "ica", "ewp"] = "precheck"  # "draft": only draft the Direction Note; "review": review the draft statements
    # "gst": the WP Agent's GST reconciliation (8 Nov 2026), with its inputs: the Drive link(s), the job settings and the
    # preparer's choices (see precheck_agent/gst/run.py).
    options: dict = {}


@app.get("/healthz")
def healthz():
    s = get_settings()
    return {"status": "ok", "version": __version__, "llm_mode": s.llm_mode, "drive_mode": s.drive_mode,
            "models": {r: model_id(r, s) for r in ("precheck", "drafter", "assistant", "vision")}}


@app.post("/precheck/runs", status_code=202, dependencies=[Depends(require_token)])
def create_run(body: RunRequest):
    """Start a pre-check for one job. Returns the run id at once; progress and the result come
    back to the PM application as events. The run id is the LangGraph thread id."""
    return {"run_id": runner.start(body.job_id, body.run_id, body.mode, body.options), "status": "running"}


class EwpCell(BaseModel):
    sheet: str
    cell: str
    value: str | float | int | None = None
    kind: Literal["money", "number", "percent", "date", "text"] = "text"


class EwpApply(BaseModel):
    workbook_b64: str
    cells: list[EwpCell]


@app.post("/precheck/ewp/apply", dependencies=[Depends(require_token)])
def ewp_apply(body: EwpApply) -> dict:
    """The accountant's corrections to an electronic workpapers file (16 Nov 2026): written into the
    workbook's input cells only - the template's formulas, macros and other parts are left as they are."""
    from .ewp.run import apply_request

    try:
        return apply_request(body.workbook_b64, [c.model_dump() for c in body.cells])
    except Exception as exc:  # a corrupt or foreign file: say so plainly
        raise HTTPException(status_code=400, detail=f"The workbook could not be updated: {exc}") from exc


class EwpViews(BaseModel):
    result: dict


@app.post("/precheck/ewp/views", dependencies=[Depends(require_token)])
def ewp_views(body: EwpViews) -> dict:
    """The web views of an electronic workpapers run finished before they existed (12 Dec 2026): each workpaper laid
    out as its sheet, and the run's fields with the empty input cells the views show."""
    from .ewp.run import views_request

    return views_request(body.result)


@app.post("/precheck/runs/{run_id}/cancel", status_code=202, dependencies=[Depends(require_token)])
def cancel_run(run_id: str):
    """A person stopped the run. The step under way finishes; nothing after it runs."""
    runner.cancel(run_id)
    return {"run_id": run_id, "status": "stopping"}


@app.get("/precheck/runs/{run_id}", dependencies=[Depends(require_token)])
def get_run(run_id: str):
    run = get_store().get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="No such run.")
    return {"run_id": run_id, "job_id": run["job_id"], "status": run["status"], "result": run["result"]}


class AskRequest(BaseModel):
    job_id: str
    question_id: str
    question: str
    history: list[dict] = []


@app.post("/precheck/ask", status_code=202, dependencies=[Depends(require_token)])
def ask_question(body: AskRequest):
    """A question about a task. Answered in the background from the knowledge store; the answer
    comes back to the PM application as an event."""
    runner.start_ask(body.job_id, body.question_id, body.question[:2000], body.history[-4:])
    return {"question_id": body.question_id, "status": "running"}


class GapsRequest(BaseModel):
    job_id: str


@app.get("/precheck/gaps/{job_id}", dependencies=[Depends(require_token)])
def gap_report(job_id: str):
    """The task's missing-information gaps by status: provisional until the case is finalised."""
    from . import gaps as GP
    from .knowledge import Scope
    from .pm_client import PMError, get_pm

    try:
        job = get_pm().get_job(job_id)
    except PMError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return GP.report(Scope.of(job))


@app.post("/precheck/gaps/sweep", status_code=202, dependencies=[Depends(require_token)])
def gap_sweep(body: GapsRequest):
    """Re-check the task's gaps now (what the background loop does every gap_sweep_minutes). The
    report comes back to the PM application as an event when anything changed."""
    runner.start_sweep(body.job_id)
    return {"job_id": body.job_id, "status": "checking"}


@app.post("/precheck/gaps/finalize", status_code=202, dependencies=[Depends(require_token)])
def gap_finalize(body: GapsRequest):
    """finalize_case: one last sweep of every gap against every document, then every gap still open is
    confirmed missing. The final report comes back to the PM application as an event."""
    runner.start_sweep(body.job_id, finalize=True)
    return {"job_id": body.job_id, "status": "finalizing"}


class LearnRequest(BaseModel):
    lesson_id: int
    job_id: str = ""
    kind: str = "other"
    item: str = ""
    note: str
    source: str = "precheck"
    scope: str = "client"
    nature: str = ""
    context: dict = {}


@app.post("/precheck/learn", status_code=202, dependencies=[Depends(require_token)])
def learn_lesson(body: LearnRequest):
    """A correction from AFIT staff: drafted as a rule in the background; the rule comes back to the
    PM application as an event."""
    runner.start_learn(body.model_dump())
    return {"lesson_id": body.lesson_id, "status": "drafting"}



class PolicyReviseRequest(BaseModel):
    feedback_id: int
    policy_id: int
    job_id: str = ""
    title: str = ""
    text: str
    scope_label: str = ""
    feedback: str
    context: str = ""


@app.post("/precheck/policies/revise", status_code=202, dependencies=[Depends(require_token)])
def revise_policy(body: PolicyReviseRequest):
    """A person's feedback on a pre-check policy (AFIT, 20 Nov 2026): the AI rewrites the policy in the
    background; the revision comes back to the PM application as an event, which keeps the old wording."""
    runner.start_policy_revision(body.model_dump())
    return {"feedback_id": body.feedback_id, "status": "revising"}


class FlushRequest(BaseModel):
    job_id: str
    client_id: str


@app.post("/precheck/jobs/flush", dependencies=[Depends(require_token)])
def flush_job(body: FlushRequest):
    """Free one task's memory (AFIT, 20 Nov 2026): called by the PM application three days after the
    task's final review. Its documents, its agents' results and its gaps leave the knowledge store."""
    if not body.client_id or not body.job_id:
        raise HTTPException(status_code=400, detail="job_id and client_id are both needed.")
    return runner.flush_job(body.client_id, body.job_id)


class DriveUpload(BaseModel):
    folder_id: str
    name: str
    workbook_b64: str
    mime_type: str = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@app.post("/precheck/drive/upload", dependencies=[Depends(require_token)])
def drive_upload(body: DriveUpload) -> dict:
    """Save a prepared workpaper into the task's Google Drive folder (AFIT, 21 Nov 2026); returns its link."""
    import base64

    from .drive import DriveError, upload_workpaper

    try:
        return upload_workpaper(body.folder_id, body.name, base64.b64decode(body.workbook_b64), body.mime_type)
    except DriveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
