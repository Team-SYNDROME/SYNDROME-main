"""Cross-platform, per-team receiver process lock."""

import atexit
import os
from pathlib import Path

_LOCK_HANDLES = []


def acquire_receiver_lock(team):
    if team not in {"member1", "member2", "member3", "member4"}:
        raise ValueError("Invalid team ID")

    directory = Path.home() / ".pids-bug-ab"
    directory.mkdir(parents=True, exist_ok=True)

    if directory.is_symlink():
        raise RuntimeError("Backup configuration directory is a symlink")

    path = directory / f"receiver-{team}.lock"

    if path.is_symlink():
        raise RuntimeError("Receiver lock file is a symlink")

    handle = path.open("a+b")

    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()

            handle.seek(0)
            msvcrt.locking(
                handle.fileno(), msvcrt.LK_NBLCK, 1
            )
        else:
            import fcntl

            fcntl.flock(
                handle.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )
    except OSError as exc:
        handle.close()
        raise RuntimeError(
            f"{team} 백업 수신 프로그램이 이미 실행 중이거나 "
            "잠금을 획득할 수 없습니다."
        ) from exc

    _LOCK_HANDLES.append(handle)
    atexit.register(handle.close)

    return handle
