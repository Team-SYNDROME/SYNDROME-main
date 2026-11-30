#!/usr/bin/env python3
"""Editable local backup destination with last-successful-path memory."""

import json
import os
import tempfile
from pathlib import Path

TEAMS = {"member1", "member2", "member3", "member4"}


def config_file(team):
    if team not in TEAMS:
        raise ValueError("Invalid team ID")

    return (
        Path.home()
        / ".pids-bug-ab"
        / f"backup-location-{team}.json"
    )


def previous_location(team):
    path = config_file(team)

    if not path.exists():
        return ""

    if not path.is_file() or path.is_symlink():
        raise RuntimeError("백업 설정 파일 형식 오류")

    record = json.loads(path.read_text(encoding="utf-8"))
    value = record.get("last_successful_destination")

    if not isinstance(value, str):
        raise RuntimeError("이전 백업 경로 설정 오류")

    return value


def ask_backup_location(team):
    try:
        from prompt_toolkit import prompt
    except ImportError as exc:
        raise RuntimeError(
            "로컬 컴퓨터에 prompt_toolkit 설치가 필요합니다: "
            "python -m pip install prompt_toolkit"
        ) from exc

    previous = previous_location(team)

    while True:
        entered = prompt(
            "백업 위치: ",
            default=previous,
        ).strip().strip('"')

        if not entered:
            print("백업 위치를 입력하세요.")
            continue

        destination = Path(entered).expanduser()

        if not destination.is_dir():
            print("존재하는 폴더를 지정하세요.")
            continue

        if destination.is_symlink():
            print("심볼릭 링크 폴더는 사용할 수 없습니다.")
            continue

        return destination.resolve()


def remember_successful_location(team, destination):
    path = config_file(team)
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.is_symlink():
        raise RuntimeError("백업 설정 심볼릭 링크 거부")

    payload = {
        "team": team,
        "last_successful_destination": str(destination),
    }

    temporary = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".backup-location-",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary = Path(file.name)
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())

        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
