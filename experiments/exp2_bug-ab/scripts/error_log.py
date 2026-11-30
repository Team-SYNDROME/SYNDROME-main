#!/usr/bin/env python3
"""Append-only detailed error records for Bug A/B experiments."""

import json
import os
import traceback
from datetime import datetime, timezone
from pathlib import Path

from error_policy import classify_error


def append_error(path, job, exc, artifact=None, outcome=None):
    path = Path(path)

    if not path.parent.is_dir():
        raise FileNotFoundError(path.parent)

    if path.is_symlink():
        raise RuntimeError("CRITICAL: 오류 기록 파일 심볼릭 링크")

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset": job["dataset"],
        "condition": job["condition"],
        "seed": job["seed"],
        "category": classify_error(exc),
        "error_type": type(exc).__name__,
        "message": str(exc),
        "artifact": str(artifact) if artifact is not None else None,
        "outcome": outcome,
        "traceback": "".join(
            traceback.format_exception(type(exc), exc, exc.__traceback__)
        ),
    }

    payload = json.dumps(record, ensure_ascii=False) + "\n"

    fd = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
        0o600,
    )

    with os.fdopen(fd, "a", encoding="utf-8") as file:
        file.write(payload)
        file.flush()
        os.fsync(file.fileno())

    return record


if __name__ == "__main__":
    print("ERROR LOG MODULE READY")
