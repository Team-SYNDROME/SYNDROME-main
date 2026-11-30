#!/usr/bin/env python3
"""Sequential orchestration of 20 Bug A/B jobs."""

import json
import os
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

from artifact_paths import artifact_path
from input_config import CONDITIONS, SEEDS
from job_controller import execute_verified_job
from error_policy import classify_error
from error_log import append_error

EXPECTED_JOBS = len(CONDITIONS) * len(SEEDS)


def run_all_jobs(team, jobs, revision):
    if len(jobs) != EXPECTED_JOBS:
        raise ValueError(
            f"CRITICAL: 작업 수 오류: {len(jobs)}"
        )

    expected_pairs = {
        (condition, seed)
        for condition in CONDITIONS
        for seed in SEEDS
    }

    actual_pairs = {
        (job["condition"], job["seed"])
        for job in jobs
    }

    if actual_pairs != expected_pairs:
        raise ValueError(
            "CRITICAL: 조건 또는 Seed 누락·중복"
        )

    if len({
        job["dataset"] for job in jobs
    }) != 1:
        raise ValueError(
            "CRITICAL: 서로 다른 데이터셋 혼합"
        )

    paths = [
        artifact_path(team, job, revision)
        for job in jobs
    ]

    if len(set(paths)) != EXPECTED_JOBS:
        raise ValueError(
            "CRITICAL: 산출물 경로 충돌"
        )

    run_root = paths[0].parent.parent
    run_root.mkdir(parents=True, exist_ok=True)

    state_file = run_root / "run_state.jsonl"
    error_file = run_root / "errors.jsonl"

    counts = {
        "COMPLETED": 0,
        "SKIPPED": 0,
        "JOB_FAILED": 0,
        "CRITICAL": 0,
        "RESOURCE_WAIT": 0,
    }

    failures = []

    print(
        f"BUG A/B 전체 작업 시작: {EXPECTED_JOBS}개",
        flush=True,
    )

    try:
        for index, (job, artifact) in enumerate(
            zip(jobs, paths), 1
        ):
            experiment_name = (
                f"bug_ab_{job['condition']}"
                f"_seed{job['seed']}"
            )

            print(
                f"\n[{index}/{EXPECTED_JOBS}] "
                f"{job['dataset']} "
                f"{job['condition']} "
                f"Seed {job['seed']}",
                flush=True,
            )

            try:
                result = execute_verified_job(
                    team,
                    job,
                    artifact,
                    experiment_name,
                    state_file,
                )

                status = result["status"]

                if status not in {
                    "COMPLETED", "SKIPPED"
                }:
                    raise RuntimeError(
                        f"CRITICAL: 알 수 없는 결과: {status}"
                    )

                counts[status] += 1

            except KeyboardInterrupt:
                print(
                    "\n사용자 중단: 이후 작업 미실행",
                    flush=True,
                )
                raise

            except Exception as exc:
                message = str(exc)
                category = classify_error(exc)

                failure = {
                    "timestamp": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "job": job,
                    "category": category,
                    "error_type": type(exc).__name__,
                    "error": message,
                    "traceback": traceback.format_exc(),
                }

                failures.append(failure)

                try:
                    append_error(
                        error_file,
                        job,
                        exc,
                        artifact=artifact,
                        outcome=(
                            "CONTINUE"
                            if category == "JOB_FAILED"
                            else "STOP"
                        ),
                    )
                except Exception as log_exc:
                    failure["category"] = "CRITICAL"
                    failure["error_log_failure"] = {
                        "error_type": type(log_exc).__name__,
                        "message": str(log_exc),
                    }
                    counts["CRITICAL"] += 1
                    print(
                        "CRITICAL: 오류 기록 저장 실패: "
                        f"{log_exc}",
                        flush=True,
                    )
                    break

                counts[category] += 1

                print(
                    f"{category}: {message}",
                    flush=True,
                )

                if category in {"CRITICAL", "RESOURCE_WAIT"}:
                    print(
                        f"{category}: 이후 작업 실행 중단",
                        flush=True,
                    )
                    break

    finally:
        processed = sum(counts.values())

        summary = {
            "team": team,
            "revision": revision,
            "total": EXPECTED_JOBS,
            "counts": counts,
            "not_executed": EXPECTED_JOBS - processed,
            "failures": failures,
        }

        summary["finished_at"] = datetime.now(
            timezone.utc
        ).isoformat()

        summary_path = run_root / "latest-run-summary.json"

        if summary_path.is_symlink():
            raise RuntimeError(
                "CRITICAL: 요약 파일 심볼릭 링크"
            )

        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=run_root,
                prefix=".summary-",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = Path(file.name)
                json.dump(
                    summary, file, ensure_ascii=False,
                    indent=2, default=str
                )
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())

            os.replace(temporary_path, summary_path)
        finally:
            if (
                temporary_path is not None
                and temporary_path.exists()
            ):
                temporary_path.unlink()

        print(
            f"SUMMARY SAVED: {summary_path}",
            flush=True,
        )

        print(
            "\n========== 실행 결과 ==========",
            flush=True,
        )
        print(
            json.dumps(
                summary,
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            flush=True,
        )

    return summary


if __name__ == "__main__":
    print("ORCHESTRATOR MODULE READY")
    print("실제 학습은 실행하지 않았습니다.")
