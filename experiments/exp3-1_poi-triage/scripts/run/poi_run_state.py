"""POI 실험 실행 상태 관리."""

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
    "RETRY_APPROVED",
}


def job_key(job):
    return (
        job["dataset"],
        int(job["seed"]),
        job["strategy"],
    )


def append_state(path, job, state, detail=None):
    if state not in VALID_STATES:
        raise ValueError(f"Invalid state: {state}")

    key = job_key(job)
    path = Path(path)

    if not path.parent.is_dir() or path.is_symlink():
        raise RuntimeError("Invalid state file path")

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset": key[0],
        "seed": key[1],
        "strategy": key[2],
        "state": state,
        "detail": detail or {},
    }

    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    flags |= getattr(os, "O_NOFOLLOW", 0)

    fd = os.open(str(path), flags, 0o600)

    with os.fdopen(fd, "a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())

    return record


def latest_states(path):
    path = Path(path)

    if not path.exists():
        return {}

    if not path.is_file() or path.is_symlink():
        raise RuntimeError("Invalid state file")

    latest = {}

    with path.open(encoding="utf-8") as file:
        for line_no, line in enumerate(file, 1):
            if not line.strip():
                continue

            try:
                record = json.loads(line)

                if record["state"] not in VALID_STATES:
                    raise ValueError("Invalid state")

                latest[job_key(record)] = record

            except (KeyError, ValueError, TypeError) as exc:
                raise RuntimeError(
                    f"State file corrupted at line {line_no}"
                ) from exc

    return latest
