"""Connect POI orchestration to the verified job controller."""

from pathlib import Path

from poi_orchestrator import orchestrate, verify_plan
from poi_run_lock import acquire_poi_locks
from poi_recovery_audit import audit_state_file
from poi_calibration_checkpoint import check_binary_calibration_checkpoint
from poi_calibration_pipeline import run_calibration
from poi_execution_integration import (
    execute_and_record,
    after_strategy_timing,
)

DATASETS = {
    "CADETS_E3": "cadets",
    "THEIA_E3": "theia",
    "CLEARSCOPE_E3": "clearscope",
}

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi")


def run_verified_plan(jobs, team, root=ROOT):
    """Execute a validated 15-job plan.

    This function has no standalone CLI entry point.
    """
    verify_plan(jobs)

    dataset = jobs[0]["dataset"]
    if dataset not in DATASETS:
        raise ValueError("Invalid dataset")

    base = Path(root) / DATASETS[dataset]
    if not base.is_dir() or base.is_symlink():
        raise RuntimeError("CRITICAL: 실험 루트 없음")

    # Ensure jobs cannot write outside the chosen dataset root.
    for job in jobs:
        expected = base / f"seed_{job['seed']}"
        if Path(job["artifact_dir"]).absolute() != expected.absolute():
            raise RuntimeError(
                "CRITICAL: Seed 산출물 경로 불일치"
            )

    state_file = base / "state.jsonl"
    timing_file = base / "timing_actual.jsonl"

    def execute(job):
        return execute_and_record(
            job, team, state_file, timing_file
        )

    def after_strategy(strategy, results):
        after_strategy_timing(
            strategy, results, timing_file, dataset
        )

        if strategy == "binary":
            print(
                "\n[CALIBRATION] Binary 5-Seed 완료. "
                "Validation epoch 후보 점검",
                flush=True,
            )
            available = check_binary_calibration_checkpoint(
                base
            )
            if not available:
                print(
                    "[CALIBRATION PENDING] Validation 결과 또는 "
                    "공통 epoch 확인 필요",
                    flush=True,
                )
            else:
                # 완료된 5개 Binary 결과로 보정값을 생성한다.
                # 기존 결과가 있으면 덮어쓰지 않는다.
                final_file = base / "calibration_final.json"

                if final_file.is_symlink():
                    raise RuntimeError(
                        "CRITICAL: 보정 결과 심볼릭 링크"
                    )

                if not final_file.exists():
                    run_calibration(base, execute=True)
                    print(
                        "[CALIBRATION GENERATED] "
                        "K/alpha 계산 완료, 승인 대기",
                        flush=True,
                    )
                elif final_file.is_file():
                    print(
                        "[CALIBRATION EXISTS] 기존 결과 보존",
                        flush=True,
                    )
                else:
                    raise RuntimeError(
                        "CRITICAL: 보정 결과 경로 오류"
                    )

    # 전체 실행 동안 팀원·데이터셋 잠금을 유지한다.
    # 정상 종료, 예외, 보정 대기 시 자동 해제된다.
    with acquire_poi_locks(team, dataset):
        # 잠금 획득 후 기존 실행 상태부터 검사한다.
        # POI_EXPLICIT_RECOVERY_HOOK
        import os
        import re
        from poi_recovery import prepare_retry

        request = os.environ.get("PIDS_POI_RECOVER", "").strip()

        if request:
            match = re.fullmatch(
                r"(binary|topk|dynamic):([0-4])",
                request
            )

            if match is None:
                raise RuntimeError(
                    "RECOVERY_INVALID: 전략:Seed 형식 필요"
                )

            strategy = match.group(1)
            seed = int(match.group(2))

            selected = [
                job for job in jobs
                if job["strategy"] == strategy
                and int(job["seed"]) == seed
            ]

            if len(selected) != 1:
                raise RuntimeError(
                    "RECOVERY_INVALID: 일치 작업 없음"
                )

            token = f"RETRY {dataset} {strategy} {seed}"

            if input(
                f"복구 승인 시 '{token}' 입력: "
            ).strip() != token:
                raise RuntimeError(
                    "RECOVERY_CANCELLED: 승인 취소"
                )

            prepare_retry(selected[0], state_file)

        audit = audit_state_file(state_file)

        if audit["requires_review"]:
            blocked = [
                f"{j['strategy']} Seed {j['seed']}: {j['state']}"
                for j in audit["jobs"]
                if j["action"] != "REVALIDATE_BEFORE_SKIP"
            ]
            raise RuntimeError(
                "RECOVERY_REVIEW_REQUIRED: "
                + "; ".join(blocked)
            )

        print(
            f"[RECOVERY AUDIT] {audit['status']}",
            flush=True,
        )

        return orchestrate(
            jobs,
            execute_job=execute,
            after_strategy=after_strategy,
        )


# POI_AUTO_BACKUP_AFTER_VERIFIED_PLAN
_original_verified_plan = run_verified_plan


def run_verified_plan(*args, **kwargs):
    import os
    import traceback

    result = _original_verified_plan(*args, **kwargs)

    # Explicit opt-in prevents unexpected GitHub uploads.
    if os.environ.get("PIDS_POI_AUTO_BACKUP") != "1":
        return result

    jobs = args[0] if args else kwargs.get("jobs")
    if not jobs:
        return result

    dataset = jobs[0]["dataset"]

    try:
        from poi_backup_cli import (
            DATASETS, completed, backup_one, backup_lock
        )

        if dataset not in DATASETS:
            return result

        # Back up only after all five seeds have all three strategies.
        if not all(completed(dataset, seed) for seed in range(5)):
            return result

        with backup_lock():
            for seed in range(5):
                try:
                    backup_one(dataset, seed)
                except Exception as exc:
                    print(
                        f"[BACKUP_PENDING] {dataset} Seed {seed}: "
                        f"{type(exc).__name__}: {exc}"
                    )

    except Exception as exc:
        # Backup errors never convert valid experiments into failures.
        print(
            "[BACKUP_PENDING] Automatic backup error: "
            f"{type(exc).__name__}: {exc}"
        )
        traceback.print_exc()

    return result
