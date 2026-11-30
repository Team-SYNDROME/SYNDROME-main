"""Connect verified POI jobs with idempotent timing records."""

import json
import math
from pathlib import Path

from poi_job_controller import execute_verified_job
from poi_timing import record_verified_job
from poi_timing_summary import summarize_actual


def find_timing(path, job):
    path = Path(path)

    if not path.exists():
        return None

    if not path.is_file() or path.is_symlink():
        raise RuntimeError("CRITICAL: 실행시간 파일 형식 오류")

    key = (job["dataset"], job["strategy"], job["seed"])
    matches = []

    with path.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue

            row = json.loads(line)

            if (
                row["dataset"],
                row["strategy"],
                row["seed"],
            ) == key:
                matches.append(row)

    if len(matches) > 1:
        raise RuntimeError(
            "CRITICAL: 동일 Seed 실행시간 중복 기록"
        )

    return matches[0] if matches else None


def execute_and_record(job, team, state_file, timing_file):
    """Run or verify one job, then reconcile its timing."""

    result = execute_verified_job(job, team, state_file)

    if result["status"] not in ("COMPLETED", "SKIPPED"):
        raise RuntimeError("CRITICAL: 미검증 실행 결과")

    run = result.get("result") or {}
    duration = run.get("duration_seconds")

    if (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration < 0
    ):
        raise RuntimeError(
            "CRITICAL: 완료 작업 실행시간 누락 또는 오류"
        )

    existing = find_timing(timing_file, job)

    if existing is None:
        # 완료 상태와 산출물 검증을 통과한 기록만 저장한다.
        record_verified_job(
            timing_file,
            job,
            {
                "status": "COMPLETED",
                "result": run,
            },
        )
    else:
        if (
            existing.get("duration_type") != "wall_clock"
            or not math.isclose(
                float(existing["duration_seconds"]),
                float(duration),
                rel_tol=0,
                abs_tol=1e-6,
            )
        ):
            raise RuntimeError(
                "CRITICAL: 기존 실행시간과 완료 기록 불일치"
            )

        print(
            f"[TIME REUSED] {job['strategy']} "
            f"Seed {job['seed']}: {duration:.2f}초",
            flush=True,
        )

    summary = summarize_actual(
        timing_file, job["dataset"]
    )

    return {
        **result,
        "timing_status": summary["status"],
    }


def after_strategy_timing(strategy, results, timing_file, dataset):
    if len(results) != 5:
        raise RuntimeError("CRITICAL: Seed 5개 미완료")

    summary = summarize_actual(timing_file, dataset)
    row = summary["strategies"][strategy]

    if row["status"] != "COMPLETED":
        raise RuntimeError(
            f"CRITICAL: {strategy} 시간 기록 미완료"
        )

    print(
        f"[STRATEGY VERIFIED] {strategy}: "
        f"{row['total_seconds']:.2f}초",
        flush=True,
    )

    return row
