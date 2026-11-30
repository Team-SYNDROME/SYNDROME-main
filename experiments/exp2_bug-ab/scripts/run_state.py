#!/usr/bin/env python3
"""Append-only execution state tracking for Bug A/B experiments."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

VALID_STATES = {
    "RUNNING",
    "COMPLETED",
    "JOB_FAILED",
    "INTERRUPTED",
    "CRITICAL",
    "RESOURCE_WAIT",
}

REQUIRED_KEYS = (
    "dataset",
    "condition",
    "seed",
)


def append_state(path, job, state, detail=None):
    if state not in VALID_STATES:
        raise ValueError(f"유효하지 않은 실행 상태: {state}")

    for key in REQUIRED_KEYS:
        if key not in job:
            raise ValueError(f"작업 정보 누락: {key}")

    path = Path(path)

    if not path.parent.is_dir():
        raise FileNotFoundError(path.parent)

    if path.is_symlink():
        raise RuntimeError("CRITICAL: 상태 파일 심볼릭 링크 거부")

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset": job["dataset"],
        "condition": job["condition"],
        "seed": job["seed"],
        "state": state,
        "detail": detail,
    }

    line = json.dumps(record, ensure_ascii=False) + "\n"

    fd = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
        0o600,
    )

    try:
        with os.fdopen(fd, "a", encoding="utf-8") as file:
            file.write(line)
            file.flush()
            os.fsync(file.fileno())
    except BaseException:
        raise

    return record


def latest_states(path):
    path = Path(path)

    if not path.exists():
        return {}

    if not path.is_file() or path.is_symlink():
        raise RuntimeError("CRITICAL: 상태 파일 형식 오류")

    latest = {}

    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            if not line.strip():
                continue

            try:
                record = json.loads(line)
                if record["state"] not in VALID_STATES:
                    raise ValueError("알 수 없는 상태")

                key = (
                    record["dataset"],
                    record["condition"],
                    int(record["seed"]),
                )
                latest[key] = record

            except (ValueError, KeyError, TypeError) as exc:
                raise RuntimeError(
                    f"CRITICAL: 상태 기록 손상: {line_number}행"
                ) from exc

    return latest
