#!/usr/bin/env python3
"""Control one Bug A/B job with persistent execution state."""

from pathlib import Path

from process_runner import run_job
from resume_guard import decide_resume
from run_state import append_state, latest_states
from retry_paths import allocate_retry_path
from error_policy import classify_error


def execute_verified_job(
    team, job, artifact, experiment_name, state_file
):
    original = Path(artifact)
    state_file = Path(state_file)

    key = (
        job["dataset"],
        job["condition"],
        int(job["seed"]),
    )

    previous = latest_states(state_file).get(key)
    state = previous["state"] if previous else None

    if state == "COMPLETED":
        detail = previous.get("detail") or {}
        if not isinstance(detail, dict):
            raise RuntimeError("CRITICAL: 완료 상태 상세 정보 오류")

        completed_path = Path(detail.get("artifact", str(original)))

        allowed = (
            completed_path == original
            or (
                completed_path.parent == original.parent
                and completed_path.name.startswith(original.name + ".attempt")
                and completed_path.name[len(original.name + ".attempt"):].isdigit()
            )
        )

        if not allowed:
            raise RuntimeError("CRITICAL: 완료 산출물 경로 불일치")

        decision = decide_resume(
            state_file, job, completed_path, experiment_name
        )

        if decision != "SKIP_COMPLETED":
            raise RuntimeError("CRITICAL: 완료 산출물 재검증 실패")

        print(
            f"SKIP COMPLETED: {job['dataset']} "
            f"{job['condition']} Seed {job['seed']}",
            flush=True,
        )

        return {
            "status": "SKIPPED",
            "artifact": str(completed_path),
            "metrics_path": str(completed_path / "seed_metrics.csv"),
        }

    if state in {"RUNNING", "INTERRUPTED"}:
        raise RuntimeError(
            f"CRITICAL: {state} 상태는 실행 프로세스 확인 후 재시도 필요"
        )

    if state == "RESOURCE_WAIT":
        detail = previous.get("detail")
        if not isinstance(detail, dict):
            raise RuntimeError("CRITICAL: 자원 대기 기록 손상")

        pending_raw = detail.get("artifact")
        if not isinstance(pending_raw, str) or not pending_raw:
            raise RuntimeError("CRITICAL: 자원 대기 경로 누락")

        pending = Path(pending_raw)

        if pending.exists() or pending.is_symlink():
            raise RuntimeError(
                "CRITICAL: 자원 대기 중 산출물 발견"
            )

        if original.is_dir() and not original.is_symlink():
            run_artifact = allocate_retry_path(
                original, "JOB_FAILED"
            )
        elif not original.exists() and not original.is_symlink():
            run_artifact = original
        else:
            raise RuntimeError(
                "CRITICAL: 기존 산출물 형식 오류"
            )

        if run_artifact != pending:
            raise RuntimeError(
                "CRITICAL: 자원 대기 재개 경로 불일치"
            )

    elif state == "JOB_FAILED":
        if original.is_dir() and not original.is_symlink():
            run_artifact = allocate_retry_path(original, state)
        elif not original.exists() and not original.is_symlink():
            run_artifact = original
        else:
            raise RuntimeError("CRITICAL: 기존 실패 산출물 형식 오류")
    else:
        decision = decide_resume(
            state_file, job, original, experiment_name
        )
        if decision != "RUN_NEW":
            raise RuntimeError("CRITICAL: 신규 실행 판단 오류")
        run_artifact = original

    append_state(
        state_file, job, "RUNNING",
        {"artifact": str(run_artifact)}
    )

    try:
        result = run_job(
            team, job, run_artifact, experiment_name
        )

        metrics_path = Path(result["metrics_path"])
        if not metrics_path.is_file():
            raise RuntimeError("JOB_FAILED: Seed 지표 CSV 없음")

    except KeyboardInterrupt:
        append_state(
            state_file, job, "INTERRUPTED",
            {"artifact": str(run_artifact)}
        )
        raise

    except Exception as exc:
        category = classify_error(exc)

        append_state(
            state_file, job, category,
            {
                "artifact": str(run_artifact),
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        )
        raise

    append_state(
        state_file, job, "COMPLETED",
        {
            "artifact": str(run_artifact),
            "metrics_path": str(metrics_path),
            "duration_seconds": result["duration_seconds"],
        },
    )

    return {**result, "status": "COMPLETED"}


if __name__ == "__main__":
    print("JOB CONTROLLER MODULE READY")
    print("실제 실험은 실행하지 않았습니다.")
