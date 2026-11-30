#!/usr/bin/env python3
"""Explicit error classification for Bug A/B automation."""

from resource_guard import ResourceWait


class JobFailed(RuntimeError):
    """A failure isolated to one independently runnable job."""


class CriticalFailure(RuntimeError):
    """An error that makes continuing unsafe or untrustworthy."""


class ExecutionDeferred(RuntimeError):
    """Execution cannot safely start under current conditions."""


def classify_error(exc):
    """Return a controlled error category from exception types."""

    if isinstance(exc, ResourceWait):
        return "RESOURCE_WAIT"

    if isinstance(exc, ExecutionDeferred):
        return "RESOURCE_WAIT"

    if isinstance(exc, CriticalFailure):
        return "CRITICAL"

    if isinstance(exc, JobFailed):
        return "JOB_FAILED"

    # Unknown errors are never assumed safe to ignore.
    return "CRITICAL"


if __name__ == "__main__":
    assert classify_error(JobFailed("test")) == "JOB_FAILED"
    assert classify_error(CriticalFailure("test")) == "CRITICAL"
    assert classify_error(ExecutionDeferred("test")) == "RESOURCE_WAIT"
    assert classify_error(RuntimeError("JOB_FAILED: misleading")) == "CRITICAL"
    assert classify_error(ValueError("unexpected")) == "CRITICAL"

    print("ERROR POLICY TEST PASSED")
