# POI_BACKUP_CLI_DISPATCH
import sys as _poi_backup_sys

if (
    len(_poi_backup_sys.argv) > 1
    and _poi_backup_sys.argv[1] in (
        "backup", "backup-status",
        "backup-retry", "backup-test"
    )
):
    from poi_backup_cli import main as _poi_backup_main
    _poi_backup_main(_poi_backup_sys.argv[1:])
    raise SystemExit(0)

#!/usr/bin/env python3
"""SYN-DROME POI runner: safe planning and preflight."""

import argparse
import shlex
from pathlib import Path

from poi_command import build_command
from poi_input_config import collect_params
from poi_run_lock import acquire_poi_locks
from poi_calibration_guard import check_calibration
from poi_orchestrator import orchestrate
from poi_calibration_checkpoint import check_binary_calibration_checkpoint

ROOT = Path("/mnt/ssd4t/swupbl")

DATASETS = {
    "1": ("CADETS_E3", "cadets"),
    "2": ("THEIA_E3", "theia"),
    "3": ("CLEARSCOPE_E3", "clearscope"),
}

TEAMS = ("member1", "member2", "member3", "member4")
SEEDS = range(5)
STRATEGIES = ("binary", "topk", "dynamic")


def select_dataset():
    print("\n===== POI 데이터셋 선택 =====")
    for key, (dataset, _) in DATASETS.items():
        print(f"[{key}] {dataset}")
    print("[0] 종료")

    while True:
        choice = input("번호 선택: ").strip()
        if choice == "0":
            return None
        if choice in DATASETS:
            return DATASETS[choice]
        print("올바른 번호를 입력하세요.")


def select_team():
    while True:
        try:
            team = input(
                "팀원 ID (member1/member2/member3/member4): "
            ).strip().lower()
        except UnicodeDecodeError:
            print("입력 인코딩 오류: 영문 ID를 다시 입력하세요.")
            continue
        if team in TEAMS:
            return team
        print("등록된 팀원 ID를 입력하세요.")


def build_plan(dataset, name, params):
    jobs = []
    root = ROOT / "experiments" / "poi" / name

    for strategy in STRATEGIES:
        for seed in SEEDS:
            job = {
                "dataset": dataset,
                "seed": seed,
                "strategy": strategy,
            }

            code_dir, command = build_command(job, params)

            jobs.append({
                **job,
                "code_dir": str(code_dir),
                "command": command,
                "artifact_dir": str(root / f"seed_{seed}"),
            })

    if len(jobs) != 15:
        raise RuntimeError("POI 작업 수 오류")

    return jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--execute",
        action="store_true",
        help="실제 POI 실행 (최종 승인 필요)",
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="실제 학습 없이 실행 흐름 모의 검증",
    )
    args = parser.parse_args()

    # 실제 실행 기능을 연결하기 전에는 항상 차단한다.

    selection = select_dataset()
    if selection is None:
        return 0

    dataset, name = selection
    team = select_team()

    params = collect_params()
    if params is None:
        return 0

    jobs = build_plan(dataset, name, params)

    # 모든 데이터셋의 Binary는 K·alpha 승인 전에도 실행할 수 있다.
    # Top-k / Dynamic은 해당 데이터셋의 승인된 보정값이 필요하다.
    try:
        calibration = check_calibration(dataset)
        calibration_ready = True
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        calibration = None
        calibration_ready = False
        print(f"\n[CALIBRATION PENDING] {dataset}: {exc}")

    if calibration_ready:
        print(
            f"\n[{dataset}] 보정 완료: K={calibration['k']}, "
            f"alpha={calibration['alpha']}"
        )
        print("해당 데이터셋의 Top-k / Dynamic 실행 준비 완료")
    else:
        print(
            f"\n[{dataset}] Binary 5개 Seed 실행 후 "
            "해당 데이터셋 Validation으로 K·alpha 보정 필요"
        )
        print("Binary 실행 가능 / Top-k·Dynamic 승인 전 실행 불가")

    with acquire_poi_locks(team, dataset):
        print("\n========== POI 실행 계획 ==========")
        print("데이터셋:", dataset)
        print("팀원:", team)
        print("Seed 수:", len(SEEDS))
        print("전략별 작업 수:", len(jobs))

        for index, job in enumerate(jobs, 1):
            print(
                f"\n[{index:02d}/15] "
                f"Seed {job['seed']} / {job['strategy']}"
            )
            print("코드:", job["code_dir"])
            print("산출물:", job["artifact_dir"])
            print("명령:", shlex.join(job["command"]))

    if args.execute:
        from poi_verified_flow import run_verified_plan
        from poi_orchestrator import verify_plan
        from poi_resource_guard import check_resources
        from poi_command import DATASETS
        from pathlib import Path

        verify_plan(jobs)
        check_resources()

        base = (
            Path("/mnt/ssd4t/swupbl/experiments/poi")
            / DATASETS[dataset]
        )
        base.mkdir(parents=True, exist_ok=True)

        print("\n===== 실제 POI 실행 최종 확인 =====")
        print("데이터셋:", dataset)
        print("팀원:", team)
        print("작업 수:", len(jobs))
        print("산출물:", base)
        print("주의: 실제 PIDSMaker 학습이 시작됩니다.")

        confirmation = input(
            "실제 실행 승인 (EXECUTE 입력): "
        ).strip()

        if confirmation != "EXECUTE":
            print("실행 취소: 산출물 변경 없음")
            return 0

        result = run_verified_plan(jobs, team)
        print("\n[POI RESULT]", result["status"])
        return 0

    if args.simulate:
        def mock_execute(job):
            print(
                f"[MOCK] {job['strategy']} "
                f"Seed {job['seed']} 완료"
            )
            return {
                "status": "COMPLETED",
                "mock": True,
            }

        def after_strategy(strategy, results):
            if strategy == "binary":
                print(
                    "[MOCK] Binary 이후 Validation 보정 단계 확인"
                )
                # 모의 실행에서는 실제 산출물을 읽거나 변경하지 않는다.

        result = orchestrate(
            jobs, mock_execute,
            after_strategy=after_strategy
        )

        print("\n모의 실행 결과:", result["status"])
        print("실제 실험은 실행하지 않았습니다.")
        return 0

    print("\n실행 계획 검증 완료.")
    print("실제 실험은 실행하지 않았습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
