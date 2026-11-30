#!/usr/bin/env python3
"""Validate PIDSMaker completion logs."""

from error_policy import JobFailed, CriticalFailure

from pathlib import Path


class LogValidationError(JobFailed):
    pass


def validate_run_log(artifact, experiment_name):
    artifact = Path(artifact)
    log_file = artifact / "logs" / f"{experiment_name}.log"

    if not log_file.is_file():
        raise LogValidationError(
            f"JOB_FAILED: 실험 로그 파일 없음: {log_file}"
        )

    if log_file.is_symlink():
        raise CriticalFailure(
            f"CRITICAL: 심볼릭 링크 로그 파일 거부: {log_file}"
        )

    with log_file.open(
        "r", encoding="utf-8", errors="replace"
    ) as file:
        completed = any(
            "Run finished." in line
            for line in file
        )

    if not completed:
        raise LogValidationError(
            f"JOB_FAILED: 실험 완료 기록 없음: {log_file}"
        )

    return {
        "log_valid": True,
        "log_path": str(log_file),
    }


if __name__ == "__main__":
    print("LOG VALIDATOR READY")
    print("실제 실험은 실행하지 않았습니다.")
