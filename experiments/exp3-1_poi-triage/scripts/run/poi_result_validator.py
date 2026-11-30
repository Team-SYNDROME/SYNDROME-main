"""Validate only the exact configured PIDSMaker POI outputs."""

from pathlib import Path
from poi_exact_paths import expected_paths, TASKS


def validate_result(job):
    artifact = Path(job["artifact_dir"])

    if not artifact.is_dir() or artifact.is_symlink():
        raise RuntimeError("JOB_FAILED: 산출물 루트 없음")

    paths = expected_paths(job)
    completed = {}

    for task in TASKS:
        path = paths[task]
        done = path / "done.txt"

        if path.is_symlink() or not path.is_dir():
            raise RuntimeError(
                f"JOB_FAILED: {task} 정확한 작업 경로 없음"
            )

        if not path.resolve().is_relative_to(artifact.resolve()):
            raise RuntimeError(
                f"CRITICAL: {task} 경로 이탈"
            )

        if done.is_symlink() or not done.is_file():
            raise RuntimeError(
                f"JOB_FAILED: {task} 완료 표시 없음"
            )

        completed[task] = [str(done)]

    result_file = paths["triage"] / "tracing_graphs" / "results.pth"

    if (
        result_file.is_symlink()
        or not result_file.is_file()
        or result_file.stat().st_size == 0
    ):
        raise RuntimeError(
            "JOB_FAILED: 해당 전략의 Triage results.pth 없음"
        )

    return {
        "dataset": job["dataset"],
        "strategy": job["strategy"],
        "artifact": str(artifact),
        "completed_tasks": completed,
        "triage_result_candidates": [str(result_file)],
        "status": "PRELIMINARY_VALIDATION_PASSED",
    }
