import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.pipeline import CircuitBreaker


class _FrozenClock:
    def __init__(self, value: float):
        self.value = value

    def __call__(self) -> float:
        return self.value

    def set(self, value: float) -> None:
        self.value = value


def _patch_clock(clock: _FrozenClock):
    # Patch both names so the test is deterministic on old (time.time) and new
    # (time.monotonic) implementations.
    return patch("src.pipeline.time.time", clock), patch("src.pipeline.time.monotonic", clock)


def test_recovery_timeout_zero_opens_half_open_with_frozen_clock():
    clock = _FrozenClock(1000.0)
    p_time, p_mono = _patch_clock(clock)
    with p_time, p_mono:
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0)
        cb.record_failure()
        cb.record_failure()  # threshold reached -> OPEN
        assert cb.state == "OPEN"
        # same clock tick (Windows-like / frozen): recovery_timeout=0 must still recover
        assert cb.can_execute() is True
        assert cb.state == "HALF_OPEN"


def test_exact_boundary_elapsed_equals_recovery_timeout_allows_probe():
    clock = _FrozenClock(1000.0)
    p_time, p_mono = _patch_clock(clock)
    with p_time, p_mono:
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=30)
        cb.record_failure()  # OPEN at t=1000
        assert cb.state == "OPEN"
        clock.set(1030.0)  # elapsed == recovery_timeout exactly
        assert cb.can_execute() is True
        assert cb.state == "HALF_OPEN"


def test_negative_time_difference_does_not_open_prematurely():
    clock = _FrozenClock(1000.0)
    p_time, p_mono = _patch_clock(clock)
    with p_time, p_mono:
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=30)
        cb.record_failure()  # OPEN at t=1000
        assert cb.state == "OPEN"
        clock.set(900.0)  # clock moved backwards
        assert cb.can_execute() is False
        assert cb.state == "OPEN"
