#!/usr/bin/env python3
"""SYN-DROME Bug A/B runner - execution planning stage."""

import argparse
import json
import sys
from pathlib import Path

from input_config import collect_config, CONDITIONS, SEEDS
from resource_guard import check_resources, ResourceWait
from run_lock import acquire_locks, TEAMS
from artifact_paths import artifact_path
from revision_guard import verify_revisions
from dataset_code import code_dir
from orchestrator import run_all_jobs
from finalize_results import finalize_results
from backup_results import create_verified_backup

ROOT = Path("/mnt/ssd4t/swupbl")

OUTPUT_ROOT = ROOT / "experiments" / "bug-ab"


def build_jobs(config):
    jobs = []
    for condition in CONDITIONS:
        for seed in SEEDS:
            jobs.append({
                "dataset": config["dataset"],
                "condition": condition,
                "seed": seed,
                "lr": config["lr"],
                "hid": config["hid"],
                "out_dim": config["out_dim"],
                "emb_dim": config["emb_dim"],
                "time_window": config["time_window"],
                "dropout": config["dropout"],
                "epochs": config["epochs"],
                "config_name": f"velox_triage_{condition}_degree_recon",
            })
    return jobs


def main():
    parser = argparse.ArgumentParser(
        description="SYN-DROME PIDSMaker Bug A/B automation"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="실제 20개 Seed 실험 실행 (명시적 지정 필요)",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=Path("/mnt/ssd4t/swupbl/bug-ab-backups"),
        help="실험 완료 후 서버 백업 디렉터리",
    )
    args = parser.parse_args()

    print("실행 팀원 선택:", ", ".join(TEAMS))
    while True:
        team = input("팀원 ID: ").strip().lower()
        if team in TEAMS:
            break
        print("오류: 등록된 팀원 ID를 입력하세요.")

    config = collect_config()
    if config is None:
        return 0

    try:
        with acquire_locks(team, config["dataset"]):
            revision = verify_revisions(config["dataset"])

            if not args.execute:
                return show_plan(config, team, revision)

            # No real training can begin before resource checks pass.
            check_resources()

            jobs = build_jobs(config)
            show_plan(config, team, revision)

            print(
                "\n[실행 모드] 실제 실험을 시작합니다.",
                flush=True,
            )

            summary = run_all_jobs(team, jobs, revision)

            completed = (
                summary["counts"]["COMPLETED"]
                + summary["counts"]["SKIPPED"]
            )

            if (
                completed != 20
                or summary["not_executed"] != 0
                or any(
                    summary["counts"][status] != 0
                    for status in (
                        "JOB_FAILED",
                        "CRITICAL",
                        "RESOURCE_WAIT",
                    )
                )
            ):
                print(
                    "실험 미완료: 통계 집계와 백업을 실행하지 않습니다.",
                    flush=True,
                )
                return 3

            result = finalize_results(team, jobs, revision)

            print("\nFINAL RESULTS:")
            print(json.dumps(
                result, ensure_ascii=False, indent=2
            ))

            backup_dir = args.backup_dir
            if not backup_dir.is_dir() or backup_dir.is_symlink():
                raise RuntimeError(
                    f"CRITICAL: 서버 백업 디렉터리 확인 필요: {backup_dir}"
                )

            run_root = Path(result["summary_path"]).parent
            backup = create_verified_backup(
                run_root, backup_dir
            )

            print("\nBACKUP VERIFIED:")
            print(json.dumps(
                backup, ensure_ascii=False, indent=2
            ))

            print("\nBUG A/B AUTOMATION COMPLETED")
            return 0

    except (ResourceWait, RuntimeError, OSError, ValueError) as exc:
        print(f"실행 보류 또는 실패: {exc}", flush=True)
        return 2


def show_plan(config, team, revision):
    jobs = build_jobs(config)
    print("\n========== BUG A/B 실행 계획 ==========")
    print(f"실행 팀원: {team}")
    print(f"기준 코드: {code_dir(config['dataset'])}")
    print(f"결과 루트: {OUTPUT_ROOT}")
    print(f"데이터셋: {config['dataset']}")
    print(f"전체 작업 수: {len(jobs)}")

    for index, job in enumerate(jobs, 1):
        output = artifact_path(team, job, revision)
        print(
            f"{index:02d}. "
            f"{job['dataset']} "
            f"{job['condition']} "
            f"Seed {job['seed']}"
        )
        print(f"    결과 경로: {output}")

    print("\n[안전 모드] 실제 실험은 실행하지 않았습니다.")
    print("실행 계획 검증 완료.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
