"""The worker pulse keeps beating during a long job and stops for a job past the limit."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from deploy import runtime


def beat_once(monkeypatch, tmp_path, since, limit=60.0):
    pulse = tmp_path / "worker.pulse"
    monkeypatch.setattr(runtime, "PULSE", pulse)
    stop = threading.Event()
    stop.set()  # one beat, then return
    runtime.keep_pulse(stop, SimpleNamespace(since=since), interval=0, limit=limit)
    return pulse.exists()


def test_an_idle_worker_beats(monkeypatch, tmp_path) -> None:
    assert beat_once(monkeypatch, tmp_path, since=None)


def test_a_running_job_within_the_limit_still_beats(monkeypatch, tmp_path) -> None:
    assert beat_once(monkeypatch, tmp_path, since=time.monotonic() - 200, limit=1800)


def test_a_job_past_the_limit_stops_the_pulse(monkeypatch, tmp_path) -> None:
    assert not beat_once(monkeypatch, tmp_path, since=time.monotonic() - 120, limit=60)
