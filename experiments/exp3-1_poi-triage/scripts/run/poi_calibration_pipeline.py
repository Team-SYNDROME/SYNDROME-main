"""CADETS 5-Seed Validation calibration pipeline."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from poi_epoch_selection import select_epoch, save_selection
from poi_calibration_bridge import collect_paths
from poi_dataset_scope import name_for_root, root_for_dataset, DATASETS

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi/cadets")
SCRIPT = Path(__file__).with_name("poi_calibration_5seed.py")


def run_calibration(root=ROOT, execute=False):
    root = Path(root)
    dataset = name_for_root(root)

    # 1. Validation 결과만 사용해 epoch 선정
    selection = select_epoch(root)
    epoch = selection["selected_epoch"]

    if selection["test_metrics_used_for_selection"]:
        raise RuntimeError("CRITICAL: Test 성능 사용 금지")

    # 2. 선정된 epoch의 5개 Seed 경로 확인
    seed_dirs = collect_paths(epoch, root)

    if set(seed_dirs) != set(range(5)):
        raise RuntimeError("CRITICAL: Seed 누락")

    output = root / "calibration_final.json"

    if output.exists() or output.is_symlink():
        raise RuntimeError(
            "기존 보정 결과가 있습니다. 덮어쓰지 않습니다."
        )

    # 3. 기존 5-Seed 보정 프로그램 재사용
    command = [
        sys.executable,
        str(SCRIPT),
        "--dataset", dataset,
    ]

    for seed in range(5):
        command += [
            "--seed-dir",
            f"{seed}={seed_dirs[seed]}",
        ]

    command += ["--output", str(output)]

    print(f"\n===== {dataset} Validation 보정 계획 =====")
    print("선정 epoch:", epoch)
    print("선정 기준:", selection["selection_method"])

    for seed in range(5):
        print(f"Seed {seed}: {seed_dirs[seed]}")

    if not execute:
        print("[DRY RUN] 실제 K·alpha 계산 미실행")
        return selection

    if not SCRIPT.is_file():
        raise FileNotFoundError(SCRIPT)

    # 4. 선정 epoch 및 근거를 보정 계산 전에 확정·저장
    selection_file = root / "epoch_selection.json"

    if selection_file.is_symlink():
        raise RuntimeError("CRITICAL: epoch 선정 파일 링크 거부")

    if selection_file.exists():
        saved = json.loads(
            selection_file.read_text(encoding="utf-8")
        )
        if (
            saved.get("dataset") != dataset
            or saved.get("selected_epoch") != epoch
            or saved.get("selection_method")
            != "LAST_COMMON_VALIDATION_EPOCH"
            or saved.get("status")
            != "EPOCH_SELECTED_PENDING_APPROVAL"
        ):
            raise RuntimeError(
                "CRITICAL: 기존 epoch 선정 기록 불일치"
            )
        print("[EPOCH] 기존 선정 기록 확인")
    else:
        save_selection(root)
        print("[EPOCH] 선정 근거 저장 완료")

    # 5. 5-Seed 보정 계산
    subprocess.run(command, check=True)

    if not output.is_file() or output.is_symlink():
        raise RuntimeError("CRITICAL: 보정 결과 생성 실패")

    result = json.loads(output.read_text(encoding="utf-8"))

    if result.get("dataset") != dataset:
        raise RuntimeError("CRITICAL: 보정 데이터셋 불일치")

    if result.get("status") != "CALIBRATED_PENDING_REVIEW":
        raise RuntimeError(
            "CRITICAL: 보정 결과 상태 확인 필요"
        )

    print("\n[CALIBRATION GENERATED]")
    print("결과:", output)
    print("상태:", result["status"])
    print("K·alpha 승인 전 실행 차단 유지")

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", choices=tuple(DATASETS), required=True)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="5-Seed Validation 보정 계산 실행",
    )
    args = parser.parse_args()

    run_calibration(root_for_dataset(args.dataset), execute=args.execute)
