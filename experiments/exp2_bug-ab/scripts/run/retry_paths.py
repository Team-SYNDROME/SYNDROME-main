#!/usr/bin/env python3
"""Allocate non-destructive retry artifact paths."""

from pathlib import Path


class RetryPathError(RuntimeError):
    pass


def allocate_retry_path(original_artifact, state, max_attempts=100):
    original = Path(original_artifact)

    if state not in {"JOB_FAILED", "INTERRUPTED"}:
        raise RetryPathError(
            f"CRITICAL: 자동 재시도 불가 상태: {state}"
        )

    if not original.exists() or original.is_symlink():
        raise RetryPathError(
            "CRITICAL: 기존 실패 산출물 확인 필요"
        )

    if not original.is_dir():
        raise RetryPathError(
            "CRITICAL: 기존 산출물 형식 오류"
        )

    for attempt in range(1, max_attempts + 1):
        candidate = original.with_name(
            f"{original.name}.attempt{attempt}"
        )

        if not candidate.exists() and not candidate.is_symlink():
            return candidate

    raise RetryPathError(
        "CRITICAL: 사용 가능한 재시도 경로 없음"
    )
