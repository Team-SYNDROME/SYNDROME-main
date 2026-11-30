#!/usr/bin/env python3
"""Bug A/B runner process locks."""

import fcntl
import re
from contextlib import contextmanager
from pathlib import Path

ROOT = Path("/mnt/ssd4t/swupbl")
LOCK_DIR = ROOT / "scripts" / "bug-ab" / "locks"
TEAMS = ("member1", "member2", "member3", "member4")


@contextmanager
def acquire_locks(team, dataset):
    if team not in TEAMS:
        raise ValueError(f"Unknown team member: {team}")

    if not re.fullmatch(r"[A-Z0-9_]+", dataset):
        raise ValueError(f"Invalid dataset: {dataset}")

    LOCK_DIR.mkdir(parents=True, exist_ok=True)

    paths = [
        LOCK_DIR / f"team-{team}.lock",
        LOCK_DIR / f"dataset-{dataset}.lock",
    ]

    handles = []

    try:
        for path in paths:
            handle = path.open("a+")
            handles.append(handle)

            try:
                fcntl.flock(
                    handle.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
            except BlockingIOError:
                raise RuntimeError(
                    f"RESOURCE_WAIT: 이미 실행 중인 작업과 충돌: {path.name}"
                )

        yield

    finally:
        for handle in reversed(handles):
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()
