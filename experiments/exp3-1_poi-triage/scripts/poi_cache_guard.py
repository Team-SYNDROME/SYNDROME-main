"""Validate exact shared upstream caches."""

from pathlib import Path
from poi_exact_paths import expected_paths, TASKS

UPSTREAM = TASKS[:-1]


def check_upstream_cache(job):
    if job["strategy"] not in ("topk", "dynamic"):
        raise ValueError("Top-k/Dynamic 전용 검사")

    artifact = Path(job["artifact_dir"])
    if not artifact.is_dir() or artifact.is_symlink():
        raise RuntimeError("CACHE_REQUIRED: Seed 산출물 없음")

    paths = expected_paths(job)

    for task in UPSTREAM:
        path = paths[task]
        done = path / "done.txt"

        if path.is_symlink() or not path.is_dir():
            raise RuntimeError(
                f"CACHE_REQUIRED: {task} 정확한 캐시 없음"
            )

        if not path.resolve().is_relative_to(artifact.resolve()):
            raise RuntimeError(f"CRITICAL: {task} 경로 이탈")

        if done.is_symlink() or not done.is_file():
            raise RuntimeError(
                f"CACHE_REQUIRED: {task} done.txt 없음"
            )

    print(
        f"[EXACT CACHE PASS] {job['dataset']} "
        f"{job['strategy']} Seed {job['seed']}",
        flush=True,
    )
    return paths
