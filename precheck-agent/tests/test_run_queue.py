"""The AI service on a small server (AFIT, 4 Dec 2026): runs that read documents take their turn - two at once went
past the service's memory limit and the kernel stopped it, with every run under way - and an answer that runs out
of room is asked once more at a lower effort."""
import threading
import time

from langchain_core.messages import AIMessage

from precheck_agent import config, llm, precheck, runner


def test_a_second_run_waits_for_the_first_and_says_so(env, monkeypatch):
    monkeypatch.setattr(runner, "_slots", None)
    started, release, order = threading.Event(), threading.Event(), []

    def fake_execute(run_id, job_id, mode="precheck", options=None):
        order.append(run_id)
        if run_id == "first":
            started.set()
            release.wait(5)
        return {"run_id": run_id, "status": "complete"}

    monkeypatch.setattr(runner, "execute", fake_execute)
    first = threading.Thread(target=runner.run_in_turn, args=("first", "job-1"))
    first.start()
    assert started.wait(5)
    second_result = {}
    second = threading.Thread(target=lambda: second_result.update(runner.run_in_turn("second", "job-2")))
    second.start()
    time.sleep(0.3)
    assert order == ["first"]  # the second has not started
    waiting = [e for e in env.pm.events if e.get("run_id") == "second" and e["type"] == "ai_precheck.progress"]
    assert waiting and waiting[0]["label"].startswith("Waiting for another AI run to finish")
    release.set()
    first.join(5)
    second.join(10)
    assert order == ["first", "second"] and second_result["status"] == "complete"


def test_a_run_stopped_while_it_waits_never_starts(env, monkeypatch):
    monkeypatch.setattr(runner, "_slots", None)
    slots = runner._run_slots()
    assert slots.acquire(blocking=False)  # another run holds the only slot
    try:
        ran = []
        monkeypatch.setattr(runner, "execute", lambda *a, **k: ran.append(a))
        runner.cancel("queued")
        result = runner.run_in_turn("queued", "job-3")
        assert result["status"] == "failed" and "before it started" in result["reason"] and not ran
    finally:
        slots.release()


def test_an_answer_out_of_room_is_asked_again_at_lower_effort(env, monkeypatch):
    calls = []

    class Model:
        def __init__(self, effort):
            self.effort = effort

        def invoke(self, messages, **kwargs):
            calls.append(self.effort)
            if self.effort == "medium":
                return AIMessage(content="{", response_metadata={"stop_reason": "max_tokens"},
                                 usage_metadata={"input_tokens": 100, "output_tokens": 16000, "total_tokens": 16100})
            return AIMessage(content='{"ok": true}', response_metadata={"stop_reason": "end_turn"},
                             usage_metadata={"input_tokens": 100, "output_tokens": 900, "total_tokens": 1000})

    monkeypatch.setattr(llm, "get_model", lambda role, s=None: Model(s.precheck_effort))
    s = config.get_settings()
    answer, usage = precheck.call_model("the job", s)
    assert answer == {"ok": True} and calls == ["medium", "low"]
    assert usage.get("output", 0) >= 16900  # the call that ran out of room is counted too
