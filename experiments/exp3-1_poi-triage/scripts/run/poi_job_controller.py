"""Control and verify one POI experiment job."""

import hashlib
import json
from pathlib import Path

from poi_process_runner import run_job
from poi_result_validator import validate_result
from poi_run_state import append_state, latest_states
from poi_execution_gate import check_execution_gate
from poi_shutdown import handle_shutdown
from poi_cache_guard import check_upstream_cache

VALID_STRATEGIES = ("binary", "topk", "dynamic")


def job_fingerprint(job):
    """Identify exact parameters and execution configuration."""
    payload = {
        key: job[key]
        for key in (
            "dataset", "seed", "strategy",
            "code_dir", "command", "artifact_dir",
        )
    }
    raw = json.dumps(
        payload, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def execute_verified_job(job, team, state_file):
    """Run one job or safely skip a verified completed job."""

    if job["strategy"] not in VALID_STRATEGIES:
        raise ValueError("Invalid strategy")

    # 모든 작업의 실행 허용 조건을 통일한다.
    check_execution_gate(job)

    state_file = Path(state_file)
    artifact = Path(job["artifact_dir"])

    if not state_file.parent.is_dir():
        raise FileNotFoundError(state_file.parent)

    fingerprint = job_fingerprint(job)

    key = (
        job["dataset"],
        int(job["seed"]),
        job["strategy"],
    )

    previous = latest_states(state_file).get(key)

    if previous:
        detail = previous.get("detail") or {}

        if detail.get("fingerprint") != fingerprint:
            raise RuntimeError(
                "CRITICAL: 기존 작업과 실행 설정 불일치"
            )

        state = previous["state"]

        if state == "COMPLETED":
            validation = validate_result(job)

            recorded = detail.get("result") or {}
            if (
                recorded.get("artifact")
                != str(artifact)
            ):
                raise RuntimeError(
                    "CRITICAL: 기존 완료 산출물 경로 불일치"
                )

            print(
                f"[SKIP] {job['dataset']} "
                f"{job['strategy']} Seed {job['seed']}"
            )

            return {
                "status": "SKIPPED",
                "result": recorded,
                "validation": validation,
            }

        if state in ("RUNNING", "INTERRUPTED"):
            raise RuntimeError(
                "CRITICAL: 이전 실행 상태 확인 필요: "
                + state
            )

        if state in (
            "JOB_FAILED", "CRITICAL", "RESOURCE_WAIT"
        ):
            raise RuntimeError(
                "이전 실패 작업은 로그와 산출물 확인 후 "
                "재시도 경로를 지정해야 합니다."
            )

    # Existing artifacts are not adopted without a verified state.
    if artifact.exists():
        if artifact.is_symlink() or not artifact.is_dir():
            raise RuntimeError(
                "CRITICAL: 산출물 루트 형식 오류"
            )

        if job["strategy"] == "binary":
            raise RuntimeError(
                "CRITICAL: Binary 신규 실행에 "
                "기존 Seed 산출물 존재"
            )

    # Top-k/Dynamic은 완료된 VELOX 캐시가 필수다.
    if job["strategy"] in ("topk", "dynamic"):
        check_upstream_cache(job)

    append_state(
        state_file, job, "RUNNING",
        {
            "fingerprint": fingerprint,
            "artifact": str(artifact),
        },
    )

    try:
        with handle_shutdown():
            result = run_job(job, artifact, team)
            validation = validate_result(job)

    except KeyboardInterrupt:
        append_state(
            state_file, job, "INTERRUPTED",
            {
                "fingerprint": fingerprint,
                "artifact": str(artifact),
            },
        )
        raise

    except Exception as exc:
        category = (
            "CRITICAL"
            if "CRITICAL:" in str(exc)
            else "JOB_FAILED"
        )
        append_state(
            state_file, job, category,
            {
                "fingerprint": fingerprint,
                "artifact": str(artifact),
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        )
        raise

    append_state(
        state_file, job, "COMPLETED",
        {
            "fingerprint": fingerprint,
            "artifact": str(artifact),
            "result": result,
            "triage_result": validation["triage_result_candidates"],
        },
    )

    print(
        f"[COMPLETED] {job['dataset']} "
        f"{job['strategy']} Seed {job['seed']} "
        f"({result['duration_seconds']:.2f}초)",
        flush=True,
    )

    return {
        "status": "COMPLETED",
        "result": result,
        "validation": validation,
    }
