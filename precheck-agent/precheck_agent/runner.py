"""Runs one pre-check: streams the graph and forwards its progress to the PM application."""
import logging
import sqlite3
import threading
import time
import uuid
from functools import lru_cache

from . import budget
from .config import get_settings
from .graph import PrecheckStop, build_graph, build_sweep_graph
from .pm_client import PMError, get_pm
from .store import get_store
from .textutil import sha

logger = logging.getLogger(__name__)

# Runs a person stopped. Checked between steps: the step under way finishes (a model call cannot
# be taken back), then nothing more runs and nothing is sent but the failure.
_cancelled: set[str] = set()
_lock = threading.Lock()


class RunStopped(Exception):
    pass


def cancel(run_id: str) -> None:
    with _lock:
        _cancelled.add(run_id)


def _check(run_id: str, started: float, deadline_s: int) -> None:
    with _lock:
        stopped = run_id in _cancelled
    if stopped:
        raise RunStopped("Stopped by a person. Nothing was changed.")
    if time.time() - started > deadline_s:
        raise RunStopped(f"The run took longer than {deadline_s // 60} minutes, so it was stopped. Nothing was changed. Please try again.")


@lru_cache
def _checkpointer():
    """Postgres checkpointer in production, SQLite otherwise. The run id is the thread id."""
    s = get_settings()
    if s.database_url.startswith("postgresql"):
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        # A pool, not one long-lived connection: steps checkpoint as they finish, and a dropped
        # connection is replaced instead of failing every later run.
        dsn = s.database_url.replace("postgresql+psycopg://", "postgresql://")
        pool = ConnectionPool(dsn, min_size=1, max_size=6, open=True,
                              kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
        saver = PostgresSaver(pool)
        saver.setup()
        return saver
    from langgraph.checkpoint.sqlite import SqliteSaver

    path = s.database_url.replace("sqlite:///", "")
    conn = sqlite3.connect((path + ".checkpoints") if path != ":memory:" else ":memory:", check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


@lru_cache
def graph():
    return build_graph(_checkpointer())


def new_run_id() -> str:
    return uuid.uuid4().hex


WP_MODES = ("gst", "wages", "ica", "ewp")


def execute_gst(run_id: str, job_id: str, options: dict, mode: str = "gst") -> dict:
    """The WP Agent's reconciliations, each its own pass (not the pre-check graph): GST (8 Nov 2026),
    wages (PAYE) and imputation (ICA) (10 Nov 2026)."""
    from .gst.run import GstStop
    from .gst.run import execute as gst_run
    from .ewp import run as ewp
    from .wp import ica, wages

    run_gst = {"gst": gst_run, "wages": wages.execute, "ica": ica.execute, "ewp": ewp.execute}[mode]

    pm, store = get_pm(), get_store()
    store.save_run(run_id, job_id, "running")
    started, deadline_s = time.time(), get_settings().run_deadline_s
    try:
        final = run_gst(run_id, job_id, options or {}, pm, check=lambda: _check(run_id, started, deadline_s))
    except (GstStop, PMError, RunStopped) as exc:
        return _fail(run_id, job_id, str(exc))
    except Exception:  # anything unexpected: say so plainly, keep the detail in the log
        logger.exception("WP Agent run %s failed", run_id)
        return _fail(run_id, job_id, "The reconciliation stopped because of an unexpected error. Nothing was changed. Please try again.")
    finally:
        with _lock:
            _cancelled.discard(run_id)
    store.save_run(run_id, job_id, final["status"], {k: v for k, v in final.items() if k != "workbook_b64"})
    pm.send_event(run_id, {"type": "ai_precheck.completed", "job_id": job_id, "result": final})
    return final


def execute(run_id: str, job_id: str, mode: str = "precheck", options: dict | None = None) -> dict:
    """Run to the end (blocking). Returns the final result, or {"status": "failed", "reason"}.
    mode "draft" stops after drafting the Direction Note (no pre-check); "gst" is the WP Agent."""
    if mode in WP_MODES:
        return execute_gst(run_id, job_id, options or {}, mode)
    pm, store = get_pm(), get_store()
    store.save_run(run_id, job_id, "running")
    final = None
    started, deadline_s = time.time(), get_settings().run_deadline_s
    try:
        _check(run_id, started, deadline_s)
        # One custom event per node goes to the job card as it happens; "updates" tells us when
        # each node has finished.
        for chunk in graph().stream(
            {"run_id": run_id, "job_id": job_id, "mode": mode, "started_at": time.time()},
            config={"configurable": {"thread_id": run_id}},
            stream_mode=["updates", "custom"],
            version="v2",
        ):
            _check(run_id, started, deadline_s)
            if chunk["type"] == "custom":
                pm.send_event(run_id, {"type": "ai_precheck.progress", "job_id": job_id, **chunk["data"]})
            elif chunk["type"] == "updates":
                for node, update in chunk["data"].items():
                    if node == "publish" and update:
                        final = update["final"]
                    elif node == "draft_directions" and update and mode == "draft":
                        final = {"run_id": run_id, "job_id": job_id, "status": "complete", "mode": "draft", **update["drafted"],
                                 "usage": update["usage"], "skipped": update["skipped"]}
                        get_store().save_run(run_id, job_id, "complete", final)
    except (PrecheckStop, PMError, RunStopped) as exc:
        return _fail(run_id, job_id, str(exc))
    except Exception:  # anything unexpected: say so plainly, keep the detail in the log
        logger.exception("Pre-check run %s failed", run_id)
        return _fail(run_id, job_id, "The pre-check stopped because of an unexpected error. Nothing was changed. Please try again.")
    finally:
        budget.release(run_id)
        with _lock:
            _cancelled.discard(run_id)
    return final or _fail(run_id, job_id, "The pre-check ended without a result. Please try again.")


def _fail(run_id: str, job_id: str, reason: str) -> dict:
    result = {"run_id": run_id, "job_id": job_id, "status": "failed", "reason": reason}
    get_store().save_run(run_id, job_id, "failed", result)
    get_pm().send_event(run_id, {"type": "ai_precheck.failed", "job_id": job_id, "reason": reason})
    return result


def fail_orphans() -> int:
    """At start-up: runs left "running" by the previous process (stopped by a restart or a
    crash) can never finish. Report them as failed so the task card does not wait for ever."""
    orphans = get_store().running_run_ids()
    for run_id, job_id in orphans:
        logger.warning("Run %s was interrupted by a restart", run_id)
        _fail(run_id, job_id, "The AI service restarted while this was running, so it stopped. Nothing was changed. Please run it again.")
    return len(orphans)


# Runs that read documents take their turn (AFIT, 4 Dec 2026): on the 2 GB server two at once went past the
# service's memory limit and the kernel stopped the service - and with it every run under way.
_slots: threading.BoundedSemaphore | None = None
_waiting: list[str] = []


def _run_slots() -> threading.BoundedSemaphore:
    global _slots
    with _lock:
        if _slots is None:
            _slots = threading.BoundedSemaphore(max(1, get_settings().max_parallel_runs))
        return _slots


def _give_back_memory() -> None:
    """After a run: what it read is freed and handed back to the system, so the service does not keep the
    high-water mark of its largest run for ever."""
    import ctypes
    import gc

    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc (Windows, macOS): nothing to trim
        pass


def run_in_turn(run_id: str, job_id: str, mode: str = "precheck", options: dict | None = None) -> dict:
    """Wait for a free slot (the card says it is waiting), then run; a run stopped while it waits never starts."""
    slots, s = _run_slots(), get_settings()
    if not slots.acquire(blocking=False):
        get_store().save_run(run_id, job_id, "running")  # a restart while waiting reports it as interrupted
        with _lock:
            _waiting.append(run_id)
        waited = 0.0
        try:
            while True:
                with _lock:
                    ahead = _waiting.index(run_id) if run_id in _waiting else 0
                    stopped = run_id in _cancelled
                if stopped:
                    with _lock:
                        _cancelled.discard(run_id)
                    return _fail(run_id, job_id, "Stopped by a person before it started. Nothing was changed.")
                if waited == 0 or int(waited) % 60 == 0:
                    try:
                        get_pm().send_event(run_id, {"type": "ai_precheck.progress", "job_id": job_id, "stage": "read", "state": "running",
                                                     "label": "Waiting for another AI run to finish" + (f" ({ahead} ahead)" if ahead else ""),
                                                     "counts": {}})
                    except PMError:
                        pass
                if slots.acquire(timeout=5):
                    break
                waited += 5
                if waited >= s.queue_wait_s:
                    return _fail(run_id, job_id, f"Waited over {s.queue_wait_s // 60} minutes for other AI runs to finish, so it was not "
                                                 "started. Nothing was changed. Please run it again.")
        finally:
            with _lock:
                if run_id in _waiting:
                    _waiting.remove(run_id)
    try:
        return execute(run_id, job_id, mode, options)
    finally:
        slots.release()
        _give_back_memory()


def start(job_id: str, run_id: str | None = None, mode: str = "precheck", options: dict | None = None) -> str:
    """Start a run in the background and return its id at once; it takes its turn (run_in_turn)."""
    run_id = run_id or new_run_id()
    threading.Thread(target=run_in_turn, args=(run_id, job_id, mode, options), name=f"precheck-{run_id[:8]}", daemon=True).start()
    return run_id


def ask_now(job_id: str, question_id: str, question: str, history: list[dict]) -> dict:
    """Answer a question about a task and send the answer to the PM application (blocking)."""
    from . import ask

    pm = get_pm()
    try:
        result = ask.answer(pm.get_job(job_id), question, history)
        pm.send_event(question_id, {"type": "ai_assistant.answered", "job_id": job_id, "result": result})
        return result
    except PMError as exc:
        reason = str(exc)
    except Exception:  # say so plainly; keep the detail in the log
        logger.exception("Answering question %s failed", question_id)
        reason = "The AI could not answer just now. Please ask again."
    pm.send_event(question_id, {"type": "ai_assistant.failed", "job_id": job_id, "reason": reason})
    return {"status": "failed", "reason": reason}


def learn_now(body: dict) -> dict:
    """Draft a lesson as a rule and send it to the PM application (blocking)."""
    from . import learn

    pm, run_id = get_pm(), f"lesson-{body['lesson_id']}"
    try:
        rule, _ = learn.draft(body)
        pm.send_event(run_id, {"type": "ai_learning.drafted", "job_id": body.get("job_id", ""), "result": rule})
        return rule
    except Exception:  # the person's note still applies; the rule can be drafted again later
        logger.exception("Drafting lesson %s failed", body.get("lesson_id"))
        pm.send_event(run_id, {"type": "ai_learning.failed", "job_id": body.get("job_id", ""), "reason": "The rule could not be drafted."})
        return {}


def revise_policy_now(body: dict) -> dict:
    """Rewrite a pre-check policy after a person's feedback and send it to the PM application (blocking)."""
    from . import policy as PO

    pm, run_id = get_pm(), f"policy-{body['feedback_id']}"
    try:
        revised, _ = PO.revise(body)
        pm.send_event(run_id, {"type": "ai_policy.revised", "job_id": body.get("job_id", ""), "result": revised})
        return revised
    except Exception:  # the feedback is kept; the policy stays as it was until it is revised
        logger.exception("Revising policy %s failed", body.get("policy_id"))
        pm.send_event(run_id, {"type": "ai_policy.failed", "job_id": body.get("job_id", ""), "reason": "The policy could not be revised."})
        return {}


def start_policy_revision(body: dict) -> None:
    threading.Thread(target=revise_policy_now, args=(body,), name=f"policy-{body['feedback_id']}", daemon=True).start()


def flush_job(client_id: str, job_id: str) -> dict:
    """Free a task's memory after its final review (AFIT, 20 Nov 2026): everything the knowledge store
    holds for it, its file list, its documents' parsed text and their embeddings. Its runs' results
    stay with the PM application; a later run reads the folder again from the start."""
    from .embeddings import get_embedder
    from .graph import INDEXED_NS, PENDING_NS, _pending_key
    from .knowledge import get_knowledge

    store = get_store()
    file_ids = list(store.get_manifest(client_id, job_id))
    entries, texts = get_knowledge().delete_task(client_id, job_id)
    name = get_embedder().name
    embedding_keys = list({sha(name, sha(t)) for t in texts})
    node_keys = [(ns, _pending_key(client_id, job_id, fid)) for fid in file_ids for ns in (PENDING_NS, INDEXED_NS)]
    counts = store.flush_job(client_id, job_id, node_keys, embedding_keys)
    logger.info("Freed the memory of task %s: %s entries, %s", job_id, entries, counts)
    return {"job_id": job_id, "entries": entries, **counts}


@lru_cache
def sweep_graph():
    return build_sweep_graph()


def sweep(job_id: str, finalize: bool = False) -> dict:
    """The autonomous re-check of one task's gaps (gaps.py): read its folder again, check the gaps
    against what is new, finalise it once settled (or now, with `finalize`). Tells the PM application
    when anything changed. Blocking; never raises (a problem is logged and tried next time)."""
    run_id = f"gaps-{job_id}-{uuid.uuid4().hex[:8]}"
    try:
        final = sweep_graph().invoke({"run_id": run_id, "job_id": job_id, "mode": "sweep", "finalize": finalize, "started_at": time.time()})
    except (PrecheckStop, PMError) as exc:
        logger.info("Gap sweep of task %s skipped: %s", job_id, exc)
        return {"status": "skipped", "reason": str(exc)}
    except Exception:
        logger.exception("Gap sweep of task %s failed", job_id)
        return {"status": "failed"}
    finally:
        budget.release(run_id)
    result = final.get("gaps") or {}
    if result.get("changed"):
        get_pm().send_event(run_id, {"type": "ai_precheck.gaps_updated", "job_id": job_id, "report": result["report"]})
    return {"status": "complete", **result}


def start_sweep(job_id: str, finalize: bool = False) -> None:
    threading.Thread(target=sweep, args=(job_id, finalize), name=f"gaps-{job_id}", daemon=True).start()


_sweeper_stop = threading.Event()


def start_sweeper() -> threading.Thread:
    """The background loop that keeps re-checking every task with gaps still open (gaps.run_sweeper)."""
    from . import gaps as GP

    thread = threading.Thread(target=GP.run_sweeper, args=(sweep, _sweeper_stop), name="gap-sweeper", daemon=True)
    thread.start()
    return thread


def start_learn(body: dict) -> None:
    threading.Thread(target=learn_now, args=(body,), name=f"learn-{body['lesson_id']}", daemon=True).start()


def start_ask(job_id: str, question_id: str, question: str, history: list[dict]) -> None:
    threading.Thread(target=ask_now, args=(job_id, question_id, question, history), name=f"ask-{question_id[:8]}", daemon=True).start()

