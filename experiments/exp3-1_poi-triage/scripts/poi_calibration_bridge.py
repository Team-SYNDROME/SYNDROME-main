"""Collect five CADETS validation results and calibrate POI."""

import argparse
import json
import re
from pathlib import Path

from poi_calibration_5seed import calibrate
from poi_dataset_scope import name_for_root, root_for_dataset, DATASETS

ROOT = Path("/mnt/ssd4t/swupbl/experiments/poi/cadets")


def collect_paths(epoch, root=ROOT):
    if type(epoch) is not int or epoch < 0:
        raise ValueError("Invalid epoch")

    dataset = name_for_root(root)
    paths = {}

    for seed in range(5):
        artifact = Path(root) / f"seed_{seed}"

        if not artifact.is_dir() or artifact.is_symlink():
            raise RuntimeError(
                f"VALIDATION_PENDING: Seed {seed} 산출물 없음"
            )

        candidates = sorted(
            artifact.glob(
                f"training/**/{dataset}/edge_losses/"
                f"val/model_epoch_{epoch}"
            )
        )

        candidates = [
            p for p in candidates
            if p.is_dir()
            and not p.is_symlink()
            and list(p.glob("*.csv"))
        ]

        if len(candidates) != 1:
            raise RuntimeError(
                f"VALIDATION_REVIEW_REQUIRED: "
                f"Seed {seed}, epoch {epoch}, "
                f"후보 {len(candidates)}개"
            )

        paths[seed] = candidates[0]

    return paths


def generate_calibration(epoch, output):
    output = Path(output)

    if output.exists() or output.is_symlink():
        raise FileExistsError(
            f"기존 보정 결과 덮어쓰기 금지: {output}"
        )

    if not output.parent.is_dir():
        raise FileNotFoundError(output.parent)

    dataset = name_for_root(output.parent)
    seed_dirs = collect_paths(epoch, output.parent)
    result = calibrate(seed_dirs, dataset)

    result["selected_epoch"] = epoch
    result["epoch_selection"] = (
        "Operator-specified; validation-based "
        "selection must be independently verified."
    )

    # 승인 전 상태로만 저장한다.
    result["status"] = "CALIBRATED_PENDING_REVIEW"

    with output.open("x", encoding="utf-8") as file:
        json.dump(
            result, file,
            ensure_ascii=False, indent=2
        )
        file.write("\n")

    print("\n===== CADETS 5-Seed 보정 결과 =====")
    print("선정 epoch:", epoch)
    print("선정 비율:", result["selected_ratio"])
    print("K:", result["k"])
    print("alpha:", result["alpha"])
    print("상태:", result["status"])
    print("결과:", output)

    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--epoch", type=int, required=True
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
    )
    parser.add_argument("--dataset", choices=tuple(DATASETS), required=True)
    args = parser.parse_args()
    expected_root = root_for_dataset(args.dataset)
    if args.output.parent != expected_root:
        raise ValueError("보정 출력 경로와 데이터셋이 일치하지 않음")
    generate_calibration(args.epoch, args.output)


if __name__ == "__main__":
    main()
