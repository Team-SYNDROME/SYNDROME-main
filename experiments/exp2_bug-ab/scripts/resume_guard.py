#!/usr/bin/env python3
"""Conservative resume validation for Bug A/B experiments."""

import csv
from pathlib import Path

from log_validator import validate_run_log
from metrics_csv import FIELDS
from run_state import latest_states


class ResumeError(RuntimeError):
    pass


def decide_resume(state_file, job, artifact, experiment_name):
    artifact = Path(artifact)
    key = (
        job["dataset"],
        job["condition"],
        int(job["seed"]),
    )

    previous = latest_states(state_file).get(key)
    state = previous["state"] if previous else None

    if state is None and not artifact.exists():
        return "RUN_NEW"

    if state != "COMPLETED":
        raise ResumeError(
            f"CRITICAL: 미완료 또는 미확인 산출물: "
            f"state={state}, artifact={artifact}"
        )

    if not artifact.is_dir() or artifact.is_symlink():
        raise ResumeError("CRITICAL: 완료 산출물 디렉터리 오류")

    try:
        validate_run_log(artifact, experiment_name)
    except Exception as exc:
        raise ResumeError(
            "CRITICAL: 완료 기록과 실행 로그 불일치"
        ) from exc

    csv_path = artifact / "seed_metrics.csv"

    if not csv_path.is_file() or csv_path.is_symlink():
        raise ResumeError("CRITICAL: 완료 CSV 누락")

    try:
        with csv_path.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != list(FIELDS):
                raise ValueError("CSV 헤더 불일치")
            rows = list(reader)

        if len(rows) != 1:
            raise ValueError("CSV 행 수 불일치")

        row = rows[0]

        for field in ("dataset", "condition", "seed"):
            if str(row[field]) != str(job[field]):
                raise ValueError(f"{field} 불일치")

    except Exception as exc:
        raise ResumeError(
            "CRITICAL: 완료 CSV 검증 실패"
        ) from exc

    return "SKIP_COMPLETED"
