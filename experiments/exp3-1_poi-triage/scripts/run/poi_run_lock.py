"""Prevent concurrent POI and Bug A/B jobs."""

import fcntl
from contextlib import contextmanager
from pathlib import Path

LOCK_DIR = Path("/mnt/ssd4t/swupbl/scripts/bug-ab/locks")

TEAMS = ("member1", "member2", "member3", "member4")
DATASETS = ("CADETS_E3", "THEIA_E3", "CLEARSCOPE_E3")


@contextmanager
def acquire_poi_locks(team, dataset):
    if team not in TEAMS:
        raise ValueError("Invalid team")

    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")

    if not LOCK_DIR.is_dir():
        raise RuntimeError("Shared lock directory missing")

    paths = [
        LOCK_DIR / f"team-{team}.lock",
        LOCK_DIR / f"dataset-{dataset}.lock",
    ]

    handles = []

    try:
        for path in paths:
            if path.is_symlink():
                raise RuntimeError("Lock symlink rejected")

            handle = path.open("a+")
            handles.append(handle)

            try:
                fcntl.flock(
                    handle.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
            except BlockingIOError:
                raise RuntimeError(
                    f"RESOURCE_WAIT: Already running: {path.name}"
                )

        yield

    finally:
        for handle in reversed(handles):
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()
